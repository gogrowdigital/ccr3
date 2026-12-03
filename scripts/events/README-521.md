# 521 – Daily event ticket report

**Script:** `scripts/events/event_ticket_report.py`
**Runs:** every morning (8 am UK) as a Claude scheduled task in the client's HighLevel cloud environment, from the day invitations go out until the event day. It can also be run by hand.

## What it sends

One email to each named team member (to their own HighLevel contact record) with:

- tickets sold so far, and places left if a capacity is given
- how many were bought since the day before
- money taken, including VAT
- which discount codes were used, and how often
- a table of everyone coming: name, email, tickets, amount paid, code and date booked

## Where the figures come from

- **Ticket orders:** HighLevel payment orders that include the Event's ticket product. Free tickets made with a 100% discount code count as well.
- **Attendee tag (optional):** anyone carrying the Event's attendee tag is added, so people added by hand are counted too.

## Setting it up for an event

Pass the event's details as arguments (nothing about the event is stored in the code):

```
python3 scripts/events/event_ticket_report.py --event "<event name and date>" \
  --product-id <ticket product id> --capacity <places> \
  --to <team email> --to <team email> --until <event date YYYY-MM-DD> [--dry-run]
```

Run with `--dry-run` first: it prints the report and sends nothing. After `--until` the script stops sending by itself.
