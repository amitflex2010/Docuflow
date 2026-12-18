# Invoice matching and differences

A confirmed invoice is compared with its purchase order, the goods received and, if the policy asks, what passed inspection. Each difference is recorded and waits for someone. Code does the comparing; the AI only puts a result into words when asked.

## When it runs

On confirming an invoice, and again for every confirmed invoice of an order when a receipt or inspection is posted or reversed, the order is closed or cancelled, the supplier accepts a new version, a difference is accepted, or someone presses "Match again". A policy change applies from the next match.

## What is compared

- **Supplier:** GSTIN when both the invoice and the supplier record have one, otherwise the name.
- **Lines:** each invoice line is paired with an order line. The pairing is suggested; a reviewer can change it or mark a line as freight.
- **Price:** after discount, against the latest order version the supplier accepted. Only an overcharge is a difference.
- **Quantity:** the running total over the order's matched invoices, against the ordered quantity (order only), received less rejected (default) or inspection-accepted.
- **Tax, line and invoice totals, freight, units, a cancelled order, a possible duplicate.**

An invoice with no purchase order chosen cannot be confirmed, so it never reaches matching.

## Policy (Settings, owner and admin)

Compare with: the order only, the order and receipts (default), or also inspections. Tolerances: quantity %, price % (both 0 by default) and an amount in rupees for tax and totals (1). An item category can have its own mode and percentages.

## Differences

The "Differences" tab lists what is open. Each can be given to accounts, purchase, warehouse or quality, with notes and evidence files (kept, never edited). Warehouse and quality see only quantity and unit differences given to them: no prices and no invoice file. Notes are visible to everyone who can see the difference, so do not write prices on a quantity difference.

A difference ends by fixing the cause (the invoice, a receipt, an inspection, the order), by rejecting the invoice, or by a manager (owner, admin, accounts manager, purchase manager) accepting it with a reason. An acceptance lapses if the figures it was given for change. A missing or wrong order line, the wrong supplier, the wrong unit or a cancelled order cannot be accepted. An order cannot be cancelled once goods are received, so reject such an invoice.

## The supplier

sees "Being checked" until the invoice is confirmed and matched, then "Accepted". If a later change (such as a reversed receipt) reopens a difference, it goes back to "Being checked".

## AI explanation

"Explain with AI" sends the stored figures and line descriptions, without supplier names, tax numbers or the file, to the model. Sentences that cite nothing, or state a figure that was not sent, are dropped. It is a paid call: one per set of figures, at most 5 per invoice.

## Upgrading

Invoices confirmed before this was added have no match yet, and their suppliers see "Being checked". Open each and press "Match again".

## Not yet

Payment terms and due dates, approval for payment and payments, credit and debit notes.
