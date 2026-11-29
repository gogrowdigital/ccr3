#!/usr/bin/env python3
"""Recount the P4 "Events attended" pipeline from live HighLevel data.

What it does, every run:
  0. Reads the event list (name, type, tags, ticket products) from the
     HighLevel custom value "Events recount settings".
  1. Ties contacts to events: anyone with an event's tag gets that event added
     to the contact field "Event where we met" (the field is never cleared, so
     hand-picked values stay).
  2. Makes sure every event in that list has a deal in P4 (each on its
     own "Event record" contact, because HighLevel allows one deal per contact
     per pipeline).
  3. For each event deal, counts leads, calls booked, paying customers,
     accredited coaches, ticket sales, revenue from leads afterwards, total
     revenue, total cost and profit, and writes them to the deal. The deal value
     is set to total revenue.
  4. Moves a deal from "Attended – following up leads" to "Results counted"
     once someone has typed in its costs.

Revenue rules: ticket sales are payments for that event's ticket products.
Any other payment by a lead counts as "revenue from leads afterwards", split
equally between every event the lead was met at, so nothing is counted twice.
Tickets for one CCR3 event are never counted under another event.

Usage:  python3 scripts/events/events_recount.py [--dry-run]
Needs:  network access to services.leadconnectorhq.com with the location's key.
        In the "CCR3 Academy HighLevel" cloud environment the proxy adds it;
        elsewhere set GHL_TOKEN. Set GHL_LOCATION_ID (see .env.example).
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

# Fixed names in HighLevel. The event list itself lives in HighLevel, in the
# custom value "Events recount settings", so it can be changed without code.
CFG = {
    "pipeline": "P4 – Events attended",
    "accreditation_pipeline": "P2 – Accreditation by cohort",
    "contact_field": "Event where we met",
    "settings_value": "Events recount settings",
    "record_tag": "internal record – not a person",
    "new_deal_stage": "Attended – following up leads",
    "costed_stage": "Results counted",
}


def api(method, path, body=None, version="2021-07-28"):
    headers = {"Version": version, "Accept": "application/json", "Content-Type": "application/json",
               "User-Agent": "ccr3-events-recount/1.0"}
    if os.environ.get("GHL_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GHL_TOKEN"]
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(4):
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"{method} {path} failed: {e.code} {e.read()[:300]!r}")


def write(method, path, body):
    if DRY:
        print("  [dry run]", method, path)
        return {}
    return api(method, path, body)


def all_contacts():
    out, page = [], 1
    while True:
        d = api("POST", "/contacts/search", {"locationId": LOC, "pageLimit": 100, "page": page})
        batch = d.get("contacts", [])
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def all_opportunities():
    out, page = [], 1
    while True:
        d = api("GET", f"/opportunities/search?location_id={LOC}&limit=100&page={page}")
        batch = d.get("opportunities", [])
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


def booked_contacts():
    """Contact ids with at least one call booked (any calendar, not cancelled)."""
    cals = api("GET", f"/calendars/?locationId={LOC}", version="2021-04-15").get("calendars", [])
    start = int(dt.datetime(2026, 1, 1).timestamp() * 1000)
    end = int((dt.datetime.now() + dt.timedelta(days=400)).timestamp() * 1000)
    ids = set()
    for c in cals:
        d = api("GET", f"/calendars/events?locationId={LOC}&calendarId={c['id']}&startTime={start}&endTime={end}",
                version="2021-04-15")
        for ev in d.get("events", []):
            if (ev.get("appointmentStatus") or "").lower() not in ("cancelled", "invalid"):
                ids.add(ev.get("contactId"))
    ids.discard(None)
    return ids


def main():
    fields = api("GET", f"/locations/{LOC}/customFields?model=all")["customFields"]
    opp_f = {f["name"]: f["id"] for f in fields if f.get("model") == "opportunity" and f["name"].startswith("Event")}
    contact_f = next(f for f in fields if f.get("model") == "contact" and f["name"] == CFG["contact_field"])
    pipelines = {p["name"]: p for p in api("GET", f"/opportunities/pipelines?locationId={LOC}")["pipelines"]}
    pipeline = pipelines[CFG["pipeline"]]
    CFG["pipeline_id"] = pipeline["id"]
    CFG["accreditation_pipeline_id"] = pipelines[CFG["accreditation_pipeline"]]["id"]
    values = api("GET", f"/locations/{LOC}/customValues").get("customValues", [])
    CFG["events"] = json.loads(next(v["value"] for v in values if v["name"] == CFG["settings_value"]))["events"]
    stage_id = {s["name"]: s["id"] for s in pipeline["stages"]}
    events = {e["name"]: e for e in CFG["events"]}

    # Keep the contact field's options in line with the config.
    missing = [n for n in events if n not in (contact_f.get("picklistOptions") or [])]
    if missing:
        print("Adding field options:", missing)
        write("PUT", f"/locations/{LOC}/customFields/{contact_f['id']}",
              {"name": contact_f["name"], "options": (contact_f.get("picklistOptions") or []) + missing})

    contacts = [c for c in all_contacts() if CFG["record_tag"] not in (c.get("tags") or [])]
    tag_to_event = {t: e["name"] for e in CFG["events"] for t in e.get("tags", [])}

    # 1. Tie contacts to events.
    met = {}
    for c in contacts:
        current = next((f.get("value") for f in c.get("customFields", []) if f["id"] == contact_f["id"]), None) or []
        if isinstance(current, str):
            current = [current]
        wanted = set(current) | {tag_to_event[t] for t in c.get("tags", []) if t in tag_to_event}
        wanted &= set(events)
        if wanted:
            met[c["id"]] = wanted
        if wanted - set(current):
            write("PUT", f"/contacts/{c['id']}", {"customFields": [{"id": contact_f["id"], "field_value": sorted(wanted)}]})

    # 2. One deal per event.
    opps = all_opportunities()
    deals = {o["name"]: o for o in opps if o["pipelineId"] == CFG["pipeline_id"]}
    for name, e in events.items():
        if name in deals:
            continue
        print("Creating deal for", name)
        rec = write("POST", "/contacts/", {"locationId": LOC, "firstName": "Event record", "lastName": name,
                                           "tags": [CFG["record_tag"]], "dnd": True})
        if DRY:
            continue
        d = write("POST", "/opportunities/", {
            "pipelineId": CFG["pipeline_id"], "locationId": LOC, "name": name, "status": "open",
            "pipelineStageId": stage_id[CFG["new_deal_stage"]], "contactId": rec["contact"]["id"],
            "customFields": [{"id": opp_f["Event type"], "field_value": e["type"]}]})
        deals[name] = d["opportunity"]

    # 3. Count.
    pays = all_payments()
    booked = booked_contacts()
    accredited = {o["contactId"] for o in opps if o["pipelineId"] == CFG["accreditation_pipeline_id"] and o["status"] == "won"}
    ticket_of = {p: e["name"] for e in CFG["events"] for p in e.get("ticket_products", [])}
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
            "Event calls booked": len(leads & booked),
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
        if costs_known and deal.get("pipelineStageId") == stage_id[CFG["new_deal_stage"]]:
            body["pipelineStageId"] = stage_id[CFG["costed_stage"]]
        print(f"{name}: leads {len(leads)}, calls {figures['Event calls booked']}, revenue £{revenue:,.2f}"
              + (f", profit £{figures['Event profit (£)']:,.2f}" if costs_known else ", costs not entered"))
        write("PUT", f"/opportunities/{deal['id']}", body)


if __name__ == "__main__":
    main()
