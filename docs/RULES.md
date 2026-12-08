# Rules Finalisation & Conflict Resolution

Priority order: the user's main specification and subsequent confirmations > Team Member A's requirements table > Team Member B's supplementary notes. All business times are fixed to UTC+0, without British Summer Time (BST). The database stores timezone-aware timestamps, and the API uses integer Unix seconds.

## Roles and Resources

| Resource | Student | Teacher (B's Teaching Staff) | Other | Admin |
| --- | --- | --- | --- | --- |
| Study Room | Bookable by all departments | Not bookable | Not bookable | Manage |
| Group-work Space | Bookable by all departments; entire room booked | Not bookable | Not bookable | Manage |
| Computer Lab | Bookable by all departments | Bookable by CS, Engineering, Mathematics | Not bookable | Manage |
| Specialist Equipment | Bookable by the resource's owning department | Bookable by the resource's owning department | Not bookable | Manage |
| Academic Support Session | Not bookable; special override disallowed | Bookable | Not bookable | Manage |
| Classroom | Hidden; not bookable; special override disallowed | Bookable | Not bookable | Manage |

Chemistry labs are bound individually to `CHEM` and physics labs to `PHYS`, rather than using a global department allowlist covering all specialist equipment. The Admin role grants management and approval privileges and does not automatically confer Teacher privileges. Except for `Classroom` (which is hidden from students), users can view unbookable resources along with their denial reasons.

"Other" is not automatically equivalent to teaching staff. When a user's programme or department changes, subsequent operations re-validate their current permissions. Special overrides cannot bypass the hard restrictions above. Team Member B's workflows allowing teachers to request Study Rooms/Group-work Spaces or cross-department specialist equipment are overridden by Team Member A's and the user's hard restrictions.

Course catalogue management is retained, but courses do not generate timetable occupancy and do not participate in resource conflict calculations. Students can view and associate only active courses under their own programme; if no programme is assigned, the course list is empty and students may still book without associating a course. Teachers use their assigned programme's catalogue if a programme is specified, or their department's catalogue otherwise; admins can manage the entire catalogue. The backend validates list, detail, and booking course associations alike—users cannot bypass this by manually submitting another course ID. Each booking has a single owner, each booking unit reserves the entire room or resource, and capacity is informational metadata only.

The sample catalogue includes one programme each for CS, ENG, MATH, CHEM, PHYS, WMG, and BUSINESS, with three sample modules per programme; WMG uses *Applied Artificial Intelligence MSc*. This represents modules eligible for association with a programme and does not imply that real students are enrolled in all of those modules. See [COURSE_SOURCES.md](COURSE_SOURCES.md) for sources and import instructions.

## Accounts and Passwords

University IDs are strings supporting formats such as `u5839963`; purely numeric IDs are not required. Regular accounts are created by admins or bulk-imported via CSV—there is no public self-registration. Newly created students must be assigned both a department and a programme, and the two must match.

Students can change their own passwords by verifying their current password and entering the new password twice. New passwords must be 8–32 characters long; spaces, Unicode characters, and passphrases are permitted, and character-class mixing (uppercase/lowercase/digits/symbols) is not enforced. Whitespace-only strings, all-numeric strings, common passwords, values too similar to the user's account ID/name/email, and the current password are rejected. Accounts created by an admin, given a new password by an admin, or bulk-imported are required to change their password on first sign-in; standard business endpoints cannot be used until this is completed. Upon a successful password change, existing sessions are invalidated and the user must sign in again.

## Time, Quotas, and Reasons

- Opening hours are 09:00–21:00 UTC daily; start and end times must fall on 15-minute boundaries within the same UTC day, lasting at least 15 minutes and at most 2 hours.
- Standard booking window: today plus the next 6 UTC dates; past times cannot be newly booked. At 14:12 on the current day, the earliest selectable free slot is 14:15, still aligned to the 15-minute grid. The calendar marks `Today` only in the date header, displaying past slots and bookable slots distinctly.
- Confirmed rule: each user may hold at most 3 quota-counting bookings per resource per usage date. `Pending` bookings count toward this quota, and bookings cancelled due to no-show remain counted; voluntary cancellations, rejections, and expired pending requests release the quota.
- Teachers' standard `Academic Support` bookings are capped at 4 total hours on the same day, including pending approval durations; exceeding this requires a special override.
- Every booking must include a reason. Special override requests must also provide at least one form of evidence: text, a link, or an attachment.
- The same user cannot book multiple resources concurrently; adjacent intervals are permitted (e.g., 10:00–11:00 and 11:00–12:00).
- Team Member B's "top-of-the-hour 1-hour slots" and "1 hour per day limit for students" are not adopted.

Special overrides may be used for requests outside the standard date window, exceeding the teacher academic support duration cap, or submitted during a suspension; they remain subject to resource eligibility, resource status, opening hours, 15-minute intervals, the 2-hour per-booking maximum, the 3-bookings-per-resource-per-day cap, and conflict checks. Special overrides are capped at 90 days in advance as an implementation limit to prevent indefinite future reservations.

## Approvals, Cancellations, and Check-In

Pending special override requests hold both the time slot and quota; they transition to `Confirmed` when approved by an admin and release both when rejected. Unapproved requests expire and release at the booking start time without recording a no-show; this is an implementation rule to prevent unreviewed requests from blocking slots indefinitely. Admins cannot approve a `Pending` request whose start time has already passed.

Bookings may be cancelled only prior to the UTC booking date, immediately releasing the time slot and quota; this is not a 24-hour advance rule. Cancellation is allowed up to 23:59:59 on the day before the usage date and disallowed starting at 00:00 on the usage date itself—applying equally to `Pending` and `Confirmed` bookings, as well as to booking owners and admins. New `Cancel Pending` requests are no longer created.

On the booking date prior to start time, only the booking reason may be edited; changing times, shortening durations, switching resources, or changing courses is prohibited to prevent shifting a booking to the next day in order to cancel it. Standard bookings prior to their usage date may still edit times/resources under the original rules, while time/resource changes on approved special bookings still require re-approval. Bookings that have already started, checked in, or been taken over cannot be edited in this manner.

Existing legacy `Cancel Pending` records retain their original handling: they continue holding the slot and quota while deferring no-show settlement, and the original check-in window remains valid. Admins may approve them to release the booking, or reject them to restore the prior status / settle a no-show based on existing check-in records; the upgrade does not delete these records.

The check-in window is inclusive at both ends: from 15 minutes before start time to 15 minutes after start time, and no later than the end time. A 10:00 booking can check in at both 09:45 and 10:15; strictly after 10:15 it is marked as a no-show. Only the booking owner's ID card identifier is accepted, evaluated against the server's receipt timestamp. The API simulates card-reader submission and cannot claim the anti-cloning capabilities of physical card hardware.

Check-out must be performed by the checked-in booking owner, opening at `max(booking_start_time, booking_end_time - 30 minutes)`. Check-out is permitted right on the boundary and late check-out remains allowed after the booking ends. For example, a 10:00–11:00 booking can check out starting at 10:30; a 10:00–10:15 booking can check out starting at 10:00. Users cannot check out before the booking starts by checking in early.

A no-show sets the booking to `Cancelled` with the reason `NO_SHOW`, immediately releasing the remaining time slot while keeping the original quota charged. Each booking generates at most one no-show event; repeated background sweeps will not issue duplicate warnings, counts, or suspensions.

Remaining intervals may be requested for takeover; the original booker cannot take over their own released booking to bypass quota limits—an implementation rule to prevent quota arbitrage. Another user taking over the slot must check in anew and is not charged a booking count quota, though resource permissions, personal conflicts, suspensions, and hard time rules are still validated. Because Team Member A's 15-minute grid rule takes precedence, Team Member B's off-grid 10:46 takeover is unsupported; valid grid-aligned takeovers at 10:30 or 10:45 are available. If a resource is overdue for check-out, the next booker cannot check in until the previous owner checks out.

## Warnings, Suspensions, and Revocations

The confirmed rule uses a rolling `30 × 24`-hour window based on exact elapsed time rather than calendar months or Team Member B's "end-of-month reset." The first valid no-show generates an in-app warning; the second triggers an immediate suspension. In-app notifications are persisted in the database, and the backend does not send real emails.

A suspension ends at `00:00 UTC` on the same calendar day of the following month as the trigger date; if the target month lacks that day number, the last day of that month is used instead. For example:

| Trigger Date | Restoration Time |
| --- | --- |
| 2026-12-01 | 2027-01-01 00:00 UTC |
| 2027-01-31 | 2027-02-28 00:00 UTC |
| 2028-01-31 | 2028-02-29 00:00 UTC |

A suspension cancels upcoming standard bookings and unapproved `Pending` requests, releasing their quotas and slots, while preserving already-approved special bookings. During a suspension, a user may still cancel eligible bookings before their usage date, check out within check-out windows, and submit new special override requests. Upon restoration, the penalty accumulation baseline resets.

Admins revoking an erroneous no-show must provide a reason, and an audit log entry is recorded; revoked events no longer count toward penalties, lifting an active suspension immediately if applicable. Cancelled bookings are not automatically restored—the user must re-book and cannot displace another user's new booking.

## Team Member B Acceptance Criteria Mapping

| B Item # | Handling in This Release |
| --- | --- |
| 1–3 | Sign-in, salted password hashing, and admin approval/revocation permissions; password hashes are additionally encrypted at rest |
| 4 | Student eligibility expanded to all departments; teachers remain restricted to Team Member A's three departments |
| 5 | Evaluated per owning department of each specific equipment item; entire room/resource booked |
| 6 | Common rooms bookable by Students; academic support sessions bookable by Teachers |
| 7 | Overridden by Team Member A's hard role restrictions; teachers cannot book Study/Group spaces |
| 8 | Students cannot book academic support sessions, even via special override |
| 9, 20 | Special overrides cannot bypass hard department restrictions |
| 10 | Changed to 15-minute grid with a 2-hour maximum duration per booking |
| 11 | Preserves the 7-day usage window |
| 12 | Changed to at most 3 bookings per user per resource per day |
| 13–17 | Governed by Team Member A's per-booking cap and grid constraints; preserves daily tutoring duration cap, personal conflicts, reasons, and evidence |
| 18 | `Pending` bookings hold slots and count toward this release's quota; student 1-hour daily limit is not used |
| 19, 21–29 | Preserves pending quota accounting, release on rejection, and concurrency mutual exclusion; same-day cancellation is disallowed by the latest rules, while legacy cancellation requests retain approval and check-in handling |
| 30–32 | Release on no-show, non-refunded original quota, quota-free takeover, and fresh check-in |
| 33 | 10:45 is valid; 10:46 is rejected by Team Member A's grid rule |
| 34 | Unique no-show per booking; no duplicate warning/suspension notifications |
| 35–36 | Uses an exact rolling 30-day window rather than Team Member B's full-day window and end-of-month reset |
| 37–38 | Suspension cleanup, retention of approved special bookings, and allowance of new special override requests |
| 39 | Uses the confirmed 00:00 UTC on the same day of the next calendar month rather than universally adding 30 days |
| 40–42 | Admin revocation, exclusion of erroneous records, and non-restoration of cancelled bookings |

This table documents requirements adaptation rather than a passed-test checklist. For actual execution scope and results, see `VALIDATION.md`.