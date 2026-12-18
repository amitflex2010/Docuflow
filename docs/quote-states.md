# Supplier quotes

A quote is the supplier's priced answer to an RFQ. It is written in the supplier portal and judged by the buyer once the RFQ closes. Prices are in rupees (INR) only.

## Versions

    (none) --save--> draft v1 --submit--> submitted v1 --revise--> draft v2 --submit--> submitted v2 ...

- A supplier has **one quote per RFQ** and any number of **versions** of it, numbered by the database (1, 2, ...). There is at most **one open draft**.
- A draft is saved as often as wanted. Each save carries the draft's `edit_version`; if another tab saved first the second save is refused with *"changed in another window"*.
- **Submit** is one database function (`submit_quote_version`). It checks the quote is complete, works out the totals in SQL, stamps `submitted_at` from the database clock (never from the browser), and marks the invitation `responded`. Two submits at once give one submitted version; the second is told it was already submitted.
- A submitted version is **frozen for every database role**, including the owner role: a trigger refuses UPDATE and DELETE on it, its lines and its files. A revision is a **new version** copied from the latest submitted one; the earlier one stays exactly as it was.
- Submit refuses, in words: no delivery days or valid-until date, a valid-until date in the past (judged on the India calendar date), a line with a quantity or price missing, no priced line, a line that is not in the RFQ.

## When a supplier may write

A supplier may save, attach, submit or revise only while `quote_may_edit` is true in the database:

- its own invitation is not `declined`, and
- the RFQ is `published` with a future deadline, **or** the buyer gave this supplier a **revision grant** that has not run out (the RFQ may be `published` or `closed`).

A cancelled or draft RFQ never accepts quotes, grant or not, and neither does one under evaluation or awarded. The API checks first to give a readable answer; the database refuses even if the API is bypassed.

## Totals

Each priced line is `quantity x price x (1 - discount%)`, rounded half-up to 2 decimals; its tax is that times the tax rate, rounded the same way; the total is subtotal + tax + freight. The portal shows a live preview using the same rounding; the figures frozen at submit come from the database.

## Who sees what, and when

| Who | Quotes |
| --- | --- |
| a supplier | its own versions and files only. Another supplier's quote, in this or another organization, does not exist for it. |
| buyer, before the RFQ closes | **sealed**: only how many suppliers have submitted. No prices, no names. Drafts are never shown. |
| buyer, after close | each supplier's latest submitted version with totals and lines, a list of its older versions, and its files (short-lived links). |
| auditor | the same as the buyer, read only. |
| requester, department head | none. |

## Revision grants

A buyer with `rfqs.manage` can let one supplier back in for 1 to 7 days, with a written reason (`POST /rfqs/{id}/invitations/{invitation}/allow-revision`). The grant

- belongs to that supplier alone; other suppliers stay shut out,
- does not reopen or change the RFQ, and a revision after close is not seen by the buyer until it is submitted (the buyer keeps seeing the last submitted version),
- expires by itself; an expired grant behaves as if there were none,
- is recorded as an RFQ event and an audit entry, and the supplier gets an email (no addresses or reasons in events or logs).

## Clarifications

A supplier can ask up to 20 questions per RFQ (1000 characters each) while it may write. The buyer answers each question once, privately to the asker, or **shared with every invited supplier**; a shared answer never names the asker. The asker is emailed that an answer is waiting (the email does not contain the answer). The buyer finds questions on the RFQ screen; there is no notification when a question arrives yet.

## Reading a quote file (AI)

A supplier can attach its own quotation (PDF, PNG, JPEG, up to 10 files, 10 MB each; Excel can be attached but is not read yet). Each readable file is queued and read by the worker:

    queued -> processing -> extracted | needs_review | failed       unsupported (Excel)       applied

The text is read (PDF text, else OCR) and sent to OpenAI with response storage off; the answer is checked by plain code, not trusted. What was read **never touches the quote** until the supplier presses *Use these values* on the current draft (the request carries the draft's `edit_version`). Applying replaces the draft's lines and the header values that were read, and never submits.

Raw model output and the normalized quote are stored in separate columns; the supplier role can read the normalized quote and the issues but not the raw output.

Anything doubtful ends in `needs_review` with an issue in plain words:

| Issue | Meaning |
| --- | --- |
| `not_a_quotation` | the model says it is not a quotation; nothing is filled in |
| `unreadable` | no text could be read (a blank scan, a damaged file) |
| `rfq_reference_mismatch` | the document refers to a different RFQ |
| `unmatched_item` | an item matches no single RFQ line (an explicit "Line 2" wins; otherwise one clearly best description, 0.6 or more); it is left out |
| `unmapped_rfq_line` | no item was found for an RFQ line |
| `unit_mismatch` | priced per a unit that differs from the RFQ's |
| `missing_price` | no price could be read for a matched line |
| `total_mismatch` | a printed line total is more than 1% off quantity x price x discount |
| `missing_valid_until`, `missing_delivery` | the date or the delivery days could not be read |
| `currency_not_inr` | priced in another currency |

A missing OpenAI key, no credit, or a refused key shows the supplier only *"Automatic reading is not available right now"*; the reason is in the worker log. A reading stuck in `processing` after its worker dies is re-queued by a sweep every 5 minutes.

A supplier may have at most 20 files read per RFQ in 24 hours; further files are stored and not read. A line whose RFQ line has a specification has a box for the supplier's answer.

**What leaves your machine:** the text of a supplier's quote file is sent to OpenAI with storage turned off, like invoices. Tell suppliers, check OpenAI's data terms, and keep a spending limit on the account.

## What the supplier database role can do

`docuflow_supplier` has column-level rights, listed in full in `tests/integration/test_supplier_isolation.py` (a test fails on any difference). In short, for quotes:

- read and write its own quote, draft versions, lines and files only while `quote_may_edit` is true; version numbers, status, totals and `submitted_at` are never writable by it (submit is a function it may call);
- delete only draft lines and draft files;
- read the outcome of readings of its own files (not the raw output) and mark one `applied`;
- read its own questions and answers shared with everyone; it cannot read who answered.
