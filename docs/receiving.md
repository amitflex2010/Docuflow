# Delivery, goods receipts and quality inspection

## The flow

1. The supplier accepts a purchase order. Goods can be received only while it stands accepted, including when part has already arrived.
2. The buyer may set a **delivery schedule**: dates and quantities per line.
3. The supplier may send a **dispatch notice** from the portal: challan number, dates, transporter and quantities.
4. The warehouse records a **goods receipt** (GRN) against the order, then posts it. An order can have many.
5. Quality **inspects** a posted receipt: accepted, rejected and held quantities per line.

## Goods receipts

    draft --post--> posted --reverse--> reversed
    draft --discard--> discarded

- A posted receipt is never edited. Reverse it with a reason and enter it again.
- A receipt with a posted inspection cannot be reversed; reverse the inspection first.
- Receiving more than the balance needs `receipts.override` and a reason, from someone who neither entered nor changed the receipt.
- Challans and photographs can be added to a draft or posted receipt. They can be removed only while it is a draft.

## Inspections

- Accepted + rejected + held must equal the quantity inspected, and a rejection needs a reason.
- A held quantity is decided by a later inspection.
- Whoever entered, changed or posted the receipt cannot inspect it. Owners and admins are no exception.
- Evidence can be added to a posted inspection and never removed.
- Conditional acceptance is not offered.

## What it does to the order

Ordered, received, balance, accepted, rejected and waiting quantities are added up from posted records each time; no counter is stored.
The order shows **Partly received** or **Fully received**. Once anything has arrived it cannot be cancelled, only closed, and a revision
cannot ask for less than has arrived or drop that line. Rejected goods do not reopen the balance: a replacement needs the override or a
revised order.

## Who may do what

| Action | Permission | Roles |
| --- | --- | --- |
| See receipts and inspections | `receipts.read` | owner, admin, purchase manager and executive, warehouse, quality, accounts, auditor |
| Record, discard, attach files | `receipts.record` | owner, admin, warehouse executive |
| Keep more than was ordered | `receipts.override` | owner, admin, purchase manager |
| Inspect and reverse inspections | `inspections.record` | owner, admin, QC executive |
| Set the delivery schedule | `purchase_orders.manage` | owner, admin, purchase executive and manager |

Warehouse and quality screens show no prices, and the warehouse does not open purchase orders or their PDFs.

The supplier sees its own dispatch notices and, per item, how much was received and rejected. It does not see reasons, inspection notes or files.

## Alerts

Checked hourly, and sent once to whoever raised the order:

- **Delivery overdue:** a scheduled quantity (or, with no schedule, the order's expected date) has passed and not arrived. Saving a new schedule or sending a new version allows one more alert.
- **Waiting for quality:** a receipt posted more than two days ago still has quantity with no decision.
