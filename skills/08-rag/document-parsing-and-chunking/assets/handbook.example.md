# Club Handbook

This handbook explains how the community cricket club runs its sessions, bookings and refunds. It is written
for members and volunteers. Where this handbook and a posted notice disagree, the most recent notice wins.

## Sessions

### Weekly schedule

Club sessions run on Fridays from 7:00pm to 9:30pm at 12 Mill Lane. Juniors train from 6:00pm to 7:00pm in the
same hall. The hall opens fifteen minutes before each session so that nets can be set up safely.

Entry is 4 pounds per adult session and 2 pounds for juniors. The first session for any new member is free. Pay
at the door by card; the club does not accept cash after the 2026 committee decision.

### Equipment

The club lends bats, pads and helmets to members who do not have their own. Equipment must be signed out in the
kit book and returned at the end of the session. Damaged kit should be reported to the kit steward, who keeps a
repair log.

- Helmets must meet the current safety standard and are checked each month.
- Junior bats are stored in the blue cabinet.
- Balls for net practice are kept separately from match balls.

## Bookings and fees

### Fee table

| Membership | Annual fee | Sessions included | Guest passes |
|---|---|---|---|
| Adult | 120 pounds | All Friday sessions | 2 |
| Junior (under 18) | 50 pounds | All junior sessions | 1 |
| Family (2 adults, up to 3 juniors) | 260 pounds | All sessions | 4 |
| Social | 20 pounds | None | 0 |

Fees are due on 1 April each year. Members who join after 1 October pay half the annual fee for the first
season.

### Online booking

Net lanes can be booked up to seven days ahead through the booking page. Each member may hold two bookings at a
time. Bookings not checked in within ten minutes of the start time are released to the waiting list.

The booking export used by the committee is produced with this query:

```sql
SELECT member_id, lane, starts_at
FROM bookings
WHERE starts_at >= CURRENT_DATE

  AND status = 'confirmed'
ORDER BY starts_at;
```

## Refunds

Refunds for annual fees are accepted within 30 days of payment if no sessions have been attended. After the
first session, fees are not refundable, but the committee may offer a transfer to another member in cases of
injury or relocation. Requests go to the treasurer by email with the payment reference. The treasurer replies
within ten working days and records every decision in the refunds register, which the committee reviews at each
quarterly meeting. Session entry fees paid at the door are never refundable. If a session is cancelled by the
club, for example because the hall is unavailable, members receive a credit for the next session instead of a
refund. Credits expire at the end of the season. Disputes about refunds are escalated to the club chair, whose
decision is final.
