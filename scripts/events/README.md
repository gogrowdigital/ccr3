# 520 – Nightly event results recount

**Pipelines:** P4 – Contacts by event, and P6 – Event costs and profit (HighLevel)
**Runs:** every night at about 2:15 am UK time, as a Claude scheduled task in the client's HighLevel cloud environment. It can also be run by hand.
**Script:** `scripts/events/events_recount.py`
**Event list:** kept in HighLevel as the custom value "Events recount settings" (Settings > Custom values), so the code needs no changes when an event is added.

## What it is for

The two pipelines let the owners see what each event they went to was worth.

- **P4 – Contacts by event** has one deal for every contact. The deal name and its Source say which event the person was met at, or how else they came in. The stage is the furthest step they have reached: New contact > Intro call booked > Discovery Session booked > Masterclass booked > Accreditation booked > Accredited > Member. The value is what they have paid through HighLevel. The script sets all of this, so deals in P4 are not moved by hand.
- **P6 – Event costs and profit** has one deal per event. Its value is the revenue that event brought in.

## How a P4 contact's stage is worked out

| Stage | Reached when |
|---|---|
| Intro call booked | Any calendar booking, an intro-call tag, or "Intro call booked" in P1 |
| Discovery Session booked | A Discovery calendar booking or payment, or "Session paid" or later in P1 |
| Masterclass booked | A masterclass or workshop tag or payment |
| Accreditation booked | A cohort tag (accred-…), an accreditation payment, or "Deposit paid" or later in P2 |
| Accredited | An accredited tag, or a won deal in P2. Workflow 327 adds the tag and wins the P2 deal when the Session Two feedback form is sent or the deal reaches "Part 2 attended". |
| Member | A member tag (and not lapsed), or Joined, Active or Renewed in P3 |

## What updates automatically on each P6 event deal

| Figure | Where it comes from |
|---|---|
| Leads collected | Contacts whose "Event where we met" includes the event, plus ticket buyers |
| Calls booked | Those leads with a booking on any calendar (not cancelled) |
| Paying customers, ticket sales, revenue from leads afterwards, total revenue | Successful HighLevel payments |
| Accredited coaches won | Those leads with a won deal in P2 – Accreditation by cohort |
| Total cost, profit | Ticket or stand cost plus travel and other costs, once someone types them in |
| Stage | Moves from "Attended – following up leads" to "Results counted" once costs are entered |

Contacts are tied to events automatically. Contacts not met at an event are labelled by route (personal referral, LinkedIn or social media, Google search, website quiz, booked a call directly, or source not recorded). Named groups, such as a cohort, can be added under "other_sources" in "Events recount settings". Anyone who carries one of an event's tags gets that event added to the contact field "Event where we met". The field can also be set by hand, and the script never removes a value.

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

## Related automation

**327 – Accreditation completed – mark Accredited, add tag and notify team** (folder 300 – Accreditation). It has two triggers:
- the Accreditation Feedback Form is sent for "Session Two";
- a P2 deal moves to "Part 2 attended".

It adds the tag `accredited`, emails the owners and the programme lead, then finds the contact's P2 deal, moves it to Accredited and marks it Won.

Open deals in P1 and P2 carry a potential value equal to the accreditation price.
