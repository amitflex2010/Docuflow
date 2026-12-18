# Invoices: submission, reading and review

## How an invoice arrives

- **Supplier portal:** on an order it has accepted (including one since closed or being revised) the supplier sends one PDF, PNG or JPEG. A cancelled order, or one never accepted, takes none.
- **Accounts:** uploads on the Documents screen (paper or email invoices) and picks the order during review.

The same file sent twice for the same order stays one record, unless the first was rejected.

## Reading

The worker reads the file's text (OCR for scans) and asks the model for the fields. Dates, currency, units, amounts and GSTINs are written one way; the model's own answer is kept and cannot be edited.

A supplier's files are read automatically up to 20 a day (a resend counts). Past that the invoice is still accepted and waits; "Process again" reads it. If reading fails, accounts can type the invoice in.

## Review

    pending --confirm--> reviewed --(a correction)--> pending
    pending or reviewed --reject--> rejected   (final)

Every invoice waits for a person. Corrections record the field, the old and new value, who and when. Two people saving at once: the second is told to reload. A confirmed invoice is matched against its order and receipts; see `matching.md`.

**Cannot be confirmed:** nothing read; no order chosen; invoice number, date, supplier name or total missing; a credit note or something that is not an invoice.

**Can be confirmed with a note:** missing taxable amount or lines; line, subtotal, tax or total arithmetic off by more than Rs 1; CGST and SGST unequal or mixed with IGST; a GSTIN that fails its format or check digit, or differs from the supplier's record; another order number on the invoice; a currency other than INR; a future date; a cancelled order; a possible duplicate.

A GSTIN check says the number is well formed, not that it is registered. Nothing is verified with the government.

**Possible duplicate:** another invoice, not rejected, with the same number (ignoring case and punctuation) from the same supplier, matched by the supplier record, else GSTIN, else name. It is a flag; nothing is discarded.

## The supplier sees

Received, Being checked, Accepted (with invoice number and total, once confirmed and matched) or Rejected (with the reason).

## Who may do what

`invoices.review` (owner, admin, accounts executive and manager) corrects, confirms and rejects. `documents.read` (also auditor and finance approver) only looks.

## Cost

Each reading records the model, instruction version, tokens and time. To show cost, set `AI_INPUT_USD_PER_MTOK` and `AI_OUTPUT_USD_PER_MTOK` in `.env` to your model's prices and run `docker compose up -d api`.
