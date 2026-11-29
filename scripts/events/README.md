# 520 – Nightly event results recount

**Pipeline:** P4 – Events attended (HighLevel)
**Runs:** every night at about 2:15 am UK time, as a Claude scheduled task in the client's HighLevel cloud environment. It can also be run by hand.
**Script:** `scripts/events/events_recount.py`
**Event list:** kept in HighLevel as the custom value "Events recount settings" (Settings > Custom values), so the code needs no changes when an event is added.

## What it is for

The P4 pipeline lets the owners see what each event they went to was worth. There is one deal per event, and the deal's value is the revenue that event brought in.

## What updates automatically

| On each event deal | Where it comes from |
|---|---|
| Leads collected | Contacts whose "Event where we met" includes the event, plus ticket buyers |
| Calls booked | Those leads with a booking on any calendar (not cancelled) |
| Paying customers, ticket sales, revenue from leads afterwards, total revenue | Successful HighLevel payments |
| Accredited coaches won | Those leads with a won deal in P2 – Accreditation by cohort |
| Total cost, profit | Ticket or stand cost plus travel and other costs, once someone types them in |
| Stage | Moves from "Attended – following up leads" to "Results counted" once costs are entered |

Contacts are tied to events automatically. Anyone who carries one of an event's tags gets that event added to the contact field "Event where we met". The field can also be set by hand, and the script never removes a value.

## Rules for counting revenue

- **Ticket sales** are payments for an event's own ticket products.
- **Revenue from leads afterwards** is any other payment by a lead. If the lead was met at more than one event, it is split equally between those events.
- **Tickets for one event** are never counted under another event.
- **Payments made outside HighLevel** are not counted until they are recorded in HighLevel.

## What people do by hand

1. **Type in each event's costs** on its deal: "Event ticket or stand cost (£)" and "Event travel and other costs (£)".
2. **Add a new event** to "Events recount settings" with its name, type, tags and any ticket products. On its next run the script adds it as an option on "Event where we met" and creates its deal.
3. **Decide what happens next.** Once the results are counted, move the deal to "Go again" or "Don't go again".

## Check or run it by hand

```
export GHL_LOCATION_ID=...   # from .env
python3 scripts/events/events_recount.py --dry-run   # shows what would change
python3 scripts/events/events_recount.py             # updates HighLevel
```
