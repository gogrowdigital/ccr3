#!/usr/bin/env python3
"""520 – Nightly event results recount.

Keeps two HighLevel pipelines up to date from live data:

  P4 – Contacts by event
      One deal per contact. The deal name and Source say which event the person
      was met at (or how else they came in). The stage shows the furthest step
      they have reached, and the value is what they have paid through HighLevel.
      Stages: New contact > Intro call booked > Discovery Session booked >
      Masterclass booked > Accreditation booked > Accredited > Member.

  P6 – Event costs and profit
      One deal per event, holding its costs (typed in by hand) and its totals:
      leads, calls booked, paying customers, accredited coaches, ticket sales,
      revenue from leads afterwards, total revenue and profit.

Every run:
  0. Reads the event list (name, type, tags, ticket products) and any other
     named lead sources from the HighLevel custom value "Events recount settings".
  1. Ties contacts to events: anyone with an event's tag gets that event added to
     the contact field "Event where we met" (values are never removed).
  2. Creates or updates each contact's P4 deal.
  3. Creates any missing event deal in P6 and updates its totals. Once costs are
     typed in, it works out profit and moves the deal from "Attended – following
     up leads" to "Results counted".

Revenue rules: ticket sales are payments for that event's ticket products. Any
other payment by a lead counts as "revenue from leads afterwards", split equally
between every event the lead was met at, so nothing is counted twice.

Usage:  python3 scripts/events/events_recount.py [--dry-run]
Needs:  network access to services.leadconnectorhq.com with the location's key.
        In the client's HighLevel cloud environment the proxy adds it; elsewhere
        set GHL_TOKEN. Set GHL_LOCATION_ID (see .env.example).
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict

BASE = "https://services.leadconnectorhq.com"
LOC = os.environ.get("GHL_LOCATION_ID") or sys.exit("Set GHL_LOCATION_ID (see .env.example)")
DRY = "--dry-run" in sys.argv

CFG = {
    # Pipelines are found by id, so renaming a pipeline in HighLevel doesn't break the run.
    # None = skip step 2. The old "Contacts by event" pipeline was retired on 3 Dec
    # and deleted on 10 Dec 2026, so the run no longer keeps one deal per contact.
    "people_pipeline": None,
    "events_pipeline": "rVHWGgkVRcNaUJKVccvC",        # Event costs and profit (reporting only)
    "discovery_pipeline": "wQ31AVXXR7NwqKr3akQq",     # P1 – CCR3 Intro
    "accreditation_pipeline": "l6GT7Eer5L7ASJXPSAOR", # P2 – Accreditation by cohort
    "membership_pipeline": "1O3h2GWGSoETDdempzRZ",    # P3 – Membership
    "contact_field": "Event where we met",
    "settings_value": "Events recount settings",
    "record_tag": "internal record – not a person",
    "new_deal_stage": "Attended – following up leads",
    "costed_stage": "Results counted",
}

# P4 stages, lowest to highest.
STAGES = ["New contact", "Intro call booked", "Discovery Session booked", "Masterclass booked",
          "Accreditation booked", "Accredited", "Member"]
MASTERCLASS_TAGS = {"masterclass booked", "behaviour masterclass attendee", "values in-depth masterclass attendee",
                    "communication workshop attendee", "behaviour-mc", "eq-mc", "values-mc"}
ACCREDITED_TAGS = {"accredited", "accredited practitioner"}
MEMBER_TAGS = {"academy member", "membership monthly", "membership annual"}
INTRO_TAGS = {"booked-intro-call", "appt booked"}
P1_DISCOVERY_STAGES = {"Session paid", "Session done / report sent", "Discovery Report paid", "Report completed",
                       "Discovery Session booked", "Discovery Session done"}
P1_INTRO_STAGES = {"Intro call booked", "Intro call done", "Discovery Report offered"}
P2_BOOKED_STAGES = {"Deposit paid", "Balance invoiced", "Balance paid, place confirmed", "Part 1 attended",
                    "Part 2 attended", "Course attended"}
P3_MEMBER_STAGES = {"Joined", "Onboarding form complete", "Active", "Renewal due", "Renewed"}


def api(method, path, body=None, version="2021-07-28"):
    headers = {"Version": version, "Accept": "application/json", "Content-Type": "application/json",
               "User-Agent": "ccr3-events-recount/1.0"}
    if os.environ.get("GHL_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GHL_TOKEN"]
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(5):
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"{method} {path} failed: {e.code} {e.read()[:300]!r}")


def write(method, path, body):
    if DRY:
        return {}
    time.sleep(0.12)  # stay well under the API rate limit
    return api(method, path, body)


def paged(path, key, page_param="page"):
    out, page = [], 1
    while True:
        d = api("GET", f"{path}&limit=100&{page_param}={page}")
        batch = d.get(key, [])
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def all_contacts():
    out, page = [], 1
    while True:
        d = api("POST", "/contacts/search", {"locationId": LOC, "pageLimit": 100, "page": page})
        batch = d.get("contacts", [])
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def all_payments():
    out, off = [], 0
    while True:
        d = api("GET", f"/payments/transactions?altId={LOC}&altType=location&limit=100&offset={off}")
        batch = d.get("data", [])
        out += batch
        if len(batch) < 100:
            return [t for t in out if t.get("status") == "succeeded" and (t.get("amount") or 0) > 0]
        off += 100


def bookings():
    """Return {contactId: {"intro", "discovery"}} for bookings that weren't cancelled."""
    cals = api("GET", f"/calendars/?locationId={LOC}", version="2021-04-15").get("calendars", [])
    start = int(dt.datetime(2025, 1, 1).timestamp() * 1000)
    end = int((dt.datetime.now() + dt.timedelta(days=400)).timestamp() * 1000)
    out = defaultdict(set)
    for c in cals:
        kind = "discovery" if "discovery" in c["name"].lower() else "intro"
        d = api("GET", f"/calendars/events?locationId={LOC}&calendarId={c['id']}&startTime={start}&endTime={end}",
                version="2021-04-15")
        for ev in d.get("events", []):
            if ev.get("contactId") and (ev.get("appointmentStatus") or "").lower() not in ("cancelled", "invalid"):
                out[ev["contactId"]].add(kind)
    return out


def other_source(c, settings):
    """How a contact came in when it wasn't an event."""
    tags = set(c.get("tags") or [])
    for rule in settings.get("other_sources", []):
        if tags & set(rule.get("tags", [])):
            return rule["label"]
    a = c.get("attributionSource") or {}
    src = (c.get("source") or "").lower()
    if any(t.startswith("referral ") and t not in ("referral partner", "referral partner possibility",
                                                    "referral application submitted") for t in tags):
        return "Not an event: personal referral"
    if "linkedin" in (a.get("referrer") or "") or a.get("sessionSource") == "Social media":
        return "Not an event: LinkedIn or social media"
    if a.get("sessionSource") == "Organic Search":
        return "Not an event: Google search"
    if "quiz" in src or "quiz-lead" in tags:
        return "Not an event: website quiz"
    if "oct-invite" in tags:
        return "Unknown: invited to an event, didn't come"
    if a.get("medium") == "calendar" or "call" in src or "calendar" in src or "discovery" in src:
        return "Not an event: booked a call directly"
    if "membership" in src:
        return "Not an event: joined membership directly"
    if a.get("medium") == "csv_import":
        return "Unknown: imported list, source not recorded"
    return "Unknown: source not recorded"


def main():
    fields = api("GET", f"/locations/{LOC}/customFields?model=all")["customFields"]
    opp_f = {f["name"]: f["id"] for f in fields if f.get("model") == "opportunity" and f["name"].startswith("Event")}
    contact_f = next(f for f in fields if f.get("model") == "contact" and f["name"] == CFG["contact_field"])
    pipelines = {p["id"]: p for p in api("GET", f"/opportunities/pipelines?locationId={LOC}")["pipelines"]}
    people_p = pipelines.get(CFG["people_pipeline"]) if CFG["people_pipeline"] else None
    events_p = pipelines[CFG["events_pipeline"]]
    people_stage = {s["name"]: s["id"] for s in people_p["stages"]} if people_p else {}
    events_stage = {s["name"]: s["id"] for s in events_p["stages"]}
    stage_name = {s["id"]: s["name"] for p in pipelines.values() for s in p["stages"]}
    pid = {k: pipelines[CFG[k]]["id"] for k in ("discovery_pipeline", "accreditation_pipeline", "membership_pipeline")}
    values = api("GET", f"/locations/{LOC}/customValues").get("customValues", [])
    settings = json.loads(next(v["value"] for v in values if v["name"] == CFG["settings_value"]))
    events = {e["name"]: e for e in settings["events"]}

    missing = [n for n in events if n not in (contact_f.get("picklistOptions") or [])]
    if missing:
        print("Adding field options:", missing)
        write("PUT", f"/locations/{LOC}/customFields/{contact_f['id']}",
              {"name": contact_f["name"], "options": (contact_f.get("picklistOptions") or []) + missing})

    contacts = [c for c in all_contacts() if CFG["record_tag"] not in (c.get("tags") or [])]
    tag_to_event = {t: e["name"] for e in settings["events"] for t in e.get("tags", [])}

    # 1. Tie contacts to events.
    met = {}
    for c in contacts:
        current = next((f.get("value") for f in c.get("customFields", []) if f["id"] == contact_f["id"]), None) or []
        if isinstance(current, str):
            current = [current]
        wanted = (set(current) | {tag_to_event[t] for t in c.get("tags", []) if t in tag_to_event}) & set(events)
        if wanted:
            met[c["id"]] = wanted
        if wanted - set(current):
            write("PUT", f"/contacts/{c['id']}", {"customFields": [{"id": contact_f["id"], "field_value": sorted(wanted)}]})

    opps = paged(f"/opportunities/search?location_id={LOC}", "opportunities")
    pays = all_payments()
    booked = bookings()
    paid = defaultdict(float)
    bought = defaultdict(set)
    for t in pays:
        paid[t.get("contactId")] += t["amount"]
        bought[t.get("contactId")].add((t.get("entitySourceName") or "").lower())
    by_contact = defaultdict(list)
    for o in opps:
        by_contact[o["contactId"]].append(o)

    # 2. One P4 deal per contact.
    moved = created = 0
    counts = defaultdict(int)
    for c in (contacts if people_p else []):
        tags = set(c.get("tags") or [])
        mine = by_contact[c["id"]]
        stages_in = {(o["pipelineId"], stage_name.get(o["pipelineStageId"])) for o in mine}
        won_p2 = any(o["pipelineId"] == pid["accreditation_pipeline"] and o["status"] == "won" for o in mine)
        reached = 0
        if booked[c["id"]] or tags & INTRO_TAGS or any(p == pid["discovery_pipeline"] and s in P1_INTRO_STAGES
                                                        for p, s in stages_in):
            reached = 1
        if "discovery" in booked[c["id"]] or any("discovery" in b for b in bought[c["id"]]) or \
                any(p == pid["discovery_pipeline"] and s in P1_DISCOVERY_STAGES for p, s in stages_in):
            reached = 2
        if tags & MASTERCLASS_TAGS or any("masterclass" in b or "workshop" in b for b in bought[c["id"]]):
            reached = 3
        if any(t.startswith("accred-") for t in tags) or "cohort enrolled" in tags or \
                "accreditation event registered without payment" in tags or \
                any("accreditation" in b for b in bought[c["id"]]) or \
                any(p == pid["accreditation_pipeline"] and s in P2_BOOKED_STAGES for p, s in stages_in):
            reached = 4
        if tags & ACCREDITED_TAGS or won_p2:
            reached = 5
        if (tags & MEMBER_TAGS and "membership lapsed" not in tags) or \
                any(p == pid["membership_pipeline"] and s in P3_MEMBER_STAGES for p, s in stages_in):
            reached = 6
        label = "; ".join(sorted(met[c["id"]])) if c["id"] in met else other_source(c, settings)
        person = (c.get("contactName") or f"{c.get('firstName') or ''} {c.get('lastName') or ''}").strip().title() \
            or (c.get("email") or "Unnamed contact")
        body = {"name": f"{person} – {label}"[:250], "source": label[:250],
                "pipelineStageId": people_stage[STAGES[reached]], "monetaryValue": round(paid[c["id"]], 2),
                "status": "open"}
        counts[STAGES[reached]] += 1
        existing = next((o for o in mine if o["pipelineId"] == people_p["id"]), None)
        if existing:
            same = (existing.get("name") == body["name"] and existing.get("source") == body["source"]
                    and existing.get("pipelineStageId") == body["pipelineStageId"]
                    and round(existing.get("monetaryValue") or 0, 2) == body["monetaryValue"])
            if not same:
                write("PUT", f"/opportunities/{existing['id']}", body)
                moved += 1
        else:
            write("POST", "/opportunities/", dict(body, pipelineId=people_p["id"], locationId=LOC, contactId=c["id"]))
            created += 1
    if not people_p:
        print("Contacts-by-event pipeline switched off: step 2 skipped.")
    else:
        print(f"P4: {len(contacts)} contacts, {created} deals created, {moved} updated. By stage: "
              + ", ".join(f"{s} {counts[s]}" for s in STAGES))

    # 3. One P6 deal per event, with its totals.
    deals = {o["name"]: o for o in opps if o["pipelineId"] == events_p["id"]}
    for name, e in events.items():
        if name in deals:
            continue
        print("Creating event deal for", name)
        rec = write("POST", "/contacts/", {"locationId": LOC, "firstName": "Event record", "lastName": name,
                                           "tags": [CFG["record_tag"]], "dnd": True})
        if DRY:
            continue
        d = write("POST", "/opportunities/", {
            "pipelineId": events_p["id"], "locationId": LOC, "name": name, "status": "open",
            "pipelineStageId": events_stage[CFG["new_deal_stage"]], "contactId": rec["contact"]["id"],
            "customFields": [{"id": opp_f["Event type"], "field_value": e["type"]}]})
        deals[name] = d["opportunity"]

    accredited = {c["id"] for c in contacts if set(c.get("tags") or []) & ACCREDITED_TAGS} | \
        {o["contactId"] for o in opps if o["pipelineId"] == pid["accreditation_pipeline"] and o["status"] == "won"}
    ticket_of = {p: e["name"] for e in settings["events"] for p in e.get("ticket_products", [])}
    by_event = defaultdict(set)
    for cid, evs in met.items():
        for n in evs:
            by_event[n].add(cid)
    tickets, after, payers = defaultdict(float), defaultdict(float), defaultdict(set)
    for t in pays:
        cid, prod, amt = t.get("contactId"), t.get("entitySourceName"), t["amount"]
        if prod in ticket_of:
            tickets[ticket_of[prod]] += amt
            payers[ticket_of[prod]].add(cid)
            by_event[ticket_of[prod]].add(cid)
        elif cid in met:
            for n in met[cid]:
                after[n] += amt / len(met[cid])
                payers[n].add(cid)

    today = dt.date.today().isoformat()
    for name in events:
        deal = deals.get(name)
        if not deal:
            continue
        cf = {f["id"]: f.get("fieldValue") for f in deal.get("customFields", [])}
        cost_parts = [cf.get(opp_f["Event ticket or stand cost (£)"]), cf.get(opp_f["Event travel and other costs (£)"])]
        costs_known = any(v not in (None, "") for v in cost_parts)
        cost = sum(float(v) for v in cost_parts if v not in (None, ""))
        revenue = round(tickets[name] + after[name], 2)
        leads = by_event[name]
        figures = {
            "Event leads collected": len(leads),
            "Event calls booked": len([c for c in leads if booked[c]]),
            "Event paying customers": len(payers[name]),
            "Event accredited coaches won": len(leads & accredited),
            "Event ticket sales (£)": round(tickets[name], 2),
            "Event revenue from leads afterwards (£)": round(after[name], 2),
            "Event total revenue (£)": revenue,
            "Event results last counted": today,
        }
        if costs_known:
            figures["Event total cost (£)"] = round(cost, 2)
            figures["Event profit (£)"] = round(revenue - cost, 2)
        body = {"monetaryValue": revenue,
                "customFields": [{"id": opp_f[k], "field_value": v} for k, v in figures.items()]}
        if costs_known and deal.get("pipelineStageId") == events_stage[CFG["new_deal_stage"]]:
            body["pipelineStageId"] = events_stage[CFG["costed_stage"]]
        print(f"P6 {name}: leads {len(leads)}, calls {figures['Event calls booked']}, revenue £{revenue:,.2f}"
              + (f", profit £{figures['Event profit (£)']:,.2f}" if costs_known else ", costs not entered"))
        write("PUT", f"/opportunities/{deal['id']}", body)


if __name__ == "__main__":
    main()
