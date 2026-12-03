#!/usr/bin/env python3
"""521 – Daily event ticket report.

Emails the team a short daily report for one ticketed HighLevel Event: how many
tickets have been bought, the money taken, which discount codes were used, and
who is coming.

Where the figures come from:
  * Ticket orders: HighLevel payment orders whose items include the Event's
    ticket product (paid orders, including £0 orders made with a 100% code).
  * Attendees: those orders, plus any contact carrying the Event's attendee tag
    (for example one added by an "Event registration" workflow), so people
    added by hand are counted too.

The report goes to each recipient's own HighLevel contact record as an email,
so it shows in their CRM conversation history as well as their inbox.

Usage:
  python3 scripts/events/event_ticket_report.py \
      --event "Networking event, Tue 12 Jan 2027" \
      --product-id <ticket product id> [--product-id <another>] \
      [--tag "<attendee tag>"] [--capacity 40] \
      --to name@example.com [--to other@example.com] \
      [--until 2027-01-12] [--dry-run]

  --until   last day to send (inclusive, UK date); after it the script exits quietly.
  --dry-run prints the report and sends nothing.

Needs network access to services.leadconnectorhq.com with the location's key
(the client's HighLevel cloud environment adds it; elsewhere set GHL_TOKEN) and
GHL_LOCATION_ID. Event names, ids and recipients are passed as arguments so no
client data lives in this file.
"""
import argparse
import datetime as dt
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://services.leadconnectorhq.com"
LOC = os.environ.get("GHL_LOCATION_ID") or sys.exit("Set GHL_LOCATION_ID (see .env.example)")


def api(method, path, body=None, version="2021-07-28"):
    headers = {"Version": version, "Accept": "application/json", "Content-Type": "application/json",
               "User-Agent": "ccr3-event-ticket-report/1.0"}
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


def all_orders():
    out, off = [], 0
    while True:
        d = api("GET", f"/payments/orders?altId={LOC}&altType=location&limit=100&offset={off}")
        batch = d.get("data", [])
        out += batch
        if len(batch) < 100:
            return out
        off += 100


def ticket_orders(product_ids):
    """Orders that include one of the ticket products and are paid (or free with a code)."""
    found = []
    for o in all_orders():
        if o.get("status") in ("cancelled", "refunded") or o.get("paymentStatus") in ("refunded", "unpaid", "failed"):
            if not (o.get("amount") == 0 and o.get("status") == "completed"):
                continue
        full = api("GET", f"/payments/orders/{o['_id']}?altId={LOC}&altType=location")
        time.sleep(0.1)
        items = full.get("items") or []
        qty = 0
        for it in items:
            prod = it.get("product") or {}
            if prod.get("_id") in product_ids or it.get("productId") in product_ids:
                qty += int(it.get("qty") or 1)
        if not qty:
            continue
        summary = full.get("amountSummary") or {}
        codes = sorted({(c.get("code") or c.get("name") or "") for c in (full.get("couponsApplied") or full.get("coupons") or [])
                        if isinstance(c, dict)} - {""})
        if not codes and full.get("couponCode"):
            codes = [full["couponCode"]]
        found.append({
            "contactId": o.get("contactId"),
            "name": (o.get("contactName") or "").strip() or "(no name)",
            "email": o.get("contactEmail") or "",
            "qty": qty,
            "paid": float(o.get("amount") or 0),
            "discount": float(summary.get("discount") or o.get("discount") or 0),
            "codes": codes,
            "when": (o.get("createdAt") or "")[:10],
        })
    return found


def tagged_contacts(tag):
    out, page = [], 1
    while True:
        d = api("POST", "/contacts/search", {"locationId": LOC, "pageLimit": 100, "page": page,
                                             "filters": [{"field": "tags", "operator": "eq", "value": tag}]})
        batch = d.get("contacts", [])
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def contact_by_email(email):
    q = urllib.parse.quote(email)
    return (api("GET", f"/contacts/search/duplicate?locationId={LOC}&email={q}") or {}).get("contact")


def build_report(event, orders, tagged, capacity, today):
    people = {}
    for o in orders:
        p = people.setdefault(o["contactId"], {"name": o["name"], "email": o["email"], "qty": 0, "paid": 0.0,
                                               "codes": set(), "when": o["when"], "source": "Ticket"})
        p["qty"] += o["qty"]
        p["paid"] += o["paid"]
        p["codes"].update(o["codes"])
        p["when"] = min(p["when"], o["when"]) if p["when"] else o["when"]
    for c in tagged:
        if c["id"] not in people:
            name = " ".join(x for x in [c.get("firstName"), c.get("lastName")] if x) or c.get("contactName") or "(no name)"
            people[c["id"]] = {"name": name, "email": c.get("email") or "", "qty": 1, "paid": 0.0,
                               "codes": set(), "when": "", "source": "Added by tag"}

    tickets = sum(p["qty"] for p in people.values())
    taken = sum(p["paid"] for p in people.values())
    new_today = sum(1 for o in orders if o["when"] == today.isoformat())
    code_counts = {}
    for o in orders:
        for c in o["codes"]:
            code_counts[c] = code_counts.get(c, 0) + o["qty"]

    places = f" of {capacity}" if capacity else ""
    left = f" ({capacity - tickets} places left)" if capacity else ""
    subject = f"{event}: {tickets}{places} tickets so far"
    rows = "".join(
        f"<tr><td style='padding:4px 8px;border-bottom:1px solid #eee'>{html.escape(p['name'])}</td>"
        f"<td style='padding:4px 8px;border-bottom:1px solid #eee'>{html.escape(p['email'])}</td>"
        f"<td style='padding:4px 8px;border-bottom:1px solid #eee;text-align:center'>{p['qty']}</td>"
        f"<td style='padding:4px 8px;border-bottom:1px solid #eee;text-align:right'>£{p['paid']:.2f}</td>"
        f"<td style='padding:4px 8px;border-bottom:1px solid #eee'>{html.escape(', '.join(sorted(p['codes'])) or '–')}</td>"
        f"<td style='padding:4px 8px;border-bottom:1px solid #eee'>{html.escape(p['when'] or p['source'])}</td></tr>"
        for p in sorted(people.values(), key=lambda p: p["name"].lower()))
    codes_line = ", ".join(f"{c}: {n}" for c, n in sorted(code_counts.items())) or "none used yet"
    body = f"""<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1a2c44">
<p><strong>{html.escape(event)}</strong>, report for {today.strftime('%A %d %B %Y')}</p>
<ul>
<li>Tickets: <strong>{tickets}{places}</strong>{left}</li>
<li>New since yesterday's report: {new_today}</li>
<li>Money taken (including VAT): £{taken:.2f}</li>
<li>Discount codes used: {html.escape(codes_line)}</li>
</ul>
<table style="border-collapse:collapse;font-size:13px">
<tr style="background:#f3f0fa"><th style="padding:4px 8px;text-align:left">Name</th><th style="padding:4px 8px;text-align:left">Email</th>
<th style="padding:4px 8px">Tickets</th><th style="padding:4px 8px;text-align:right">Paid</th>
<th style="padding:4px 8px;text-align:left">Code</th><th style="padding:4px 8px;text-align:left">Booked on</th></tr>
{rows or "<tr><td colspan='6' style='padding:4px 8px'>No tickets yet.</td></tr>"}
</table>
<p style="color:#666;font-size:12px">Sent automatically every morning by 521 – Daily event ticket report.</p>
</div>"""
    return subject, body, tickets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True)
    ap.add_argument("--product-id", action="append", required=True)
    ap.add_argument("--tag")
    ap.add_argument("--capacity", type=int)
    ap.add_argument("--to", action="append", required=True)
    ap.add_argument("--until")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    today = dt.datetime.now(dt.timezone.utc).astimezone().date()
    try:
        from zoneinfo import ZoneInfo
        today = dt.datetime.now(ZoneInfo("Europe/London")).date()
    except Exception:
        pass
    if a.until and today > dt.date.fromisoformat(a.until):
        print(f"Past {a.until}; nothing to send.")
        return

    orders = ticket_orders(set(a.product_id))
    tagged = tagged_contacts(a.tag) if a.tag else []
    subject, body, tickets = build_report(a.event, orders, tagged, a.capacity, today)
    print(subject)
    if a.dry_run:
        print(body)
        return
    for email in a.to:
        c = contact_by_email(email)
        if not c:
            print(f"No contact record for {email}; skipped.")
            continue
        api("POST", "/conversations/messages",
            {"type": "Email", "contactId": c["id"], "subject": subject, "html": body}, version="2021-04-15")
        print(f"Sent to {email}")


if __name__ == "__main__":
    main()
