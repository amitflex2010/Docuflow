# Purchase orders

An approved award becomes one purchase order for each winning supplier. The order copies the award; it is never worked out again from the quotes.

## States

    draft --submit--> approval_pending --approve--> approved --send--> sent --accept--> acknowledged --close--> closed
      ^                     |                                          |
      +---return or reject--+                                          +--reject--> rejected_by_supplier
                                                                       +--ask for a change--> change_requested

    sent, acknowledged, change_requested, rejected_by_supplier --revise--> revision_pending
    any state except cancelled and closed --cancel--> cancelled

- A submit that needs no second person goes straight from `draft` to `approved`.
- A **revision** is a new numbered version copied from the one last sent. It goes through the same submit, approval and send. Sending it replaces the old version and clears the supplier's acceptance.
- **Discarding** a revision that has not been sent returns the order to where it stood. The dropped version is kept, so version numbers can skip.
- Goods may be received only against an `acknowledged` order. Once any have arrived it can be closed but not cancelled: see [receiving.md](receiving.md).

## Who may do what

| Action | Permission | Roles |
| --- | --- | --- |
| Read | `purchase_orders.read` | owner, admin, purchase executive and manager, accounts, finance approver, auditor |
| Create, edit, submit, send, revise | `purchase_orders.manage` | owner, admin, purchase executive and manager |
| Cancel an order never sent | `purchase_orders.manage` | as above |
| Approve, cancel or close a sent order | `purchase_orders.approve` | owner, admin, purchase manager, finance approver |

## Editing and approval

On a draft you may change quantities, rates, discount, GST, freight, terms, the delivery address, the expected date and notes, and leave a line out. A line cannot be added.

An order that repeats its award is approved on submit, because a second person already approved the award. It needs a second person when:

- quantity, rate, discount, GST or freight differ from the award, or a line is left out;
- payment or delivery terms differ;
- the quote's validity date has passed; or
- **Settings** asks for approval of every order.

A changed address, expected date or note alone needs no approval. Each version is compared with the award, not with the version before it. An order whose total is above the organization's high-value limit, or whose award needed the higher level (by its total or its item categories), needs an owner, admin or finance approver. Whoever submitted cannot approve.

## Sending and the supplier's answer

Sending stores the version as a PDF, freezes it in the database, and emails the contact who was invited to quote. The email carries no prices. If it cannot be delivered, the order says so.

In the portal a supplier sees only its own orders, and only versions that were sent. While you revise, it sees the last sent version and "being revised", and cannot answer. It may **accept**, **reject** or **ask for a change**, once for each sent version; the last two need a note. Whoever created the order is emailed.

An order with no answer two days after sending gets one reminder.

## Cancelling and closing

Both need a reason, which the supplier is not told. A cancelled order that had been sent is announced by email, and stays visible in the portal as cancelled. A new order can then be made from the same award.

## The PDF

- One GST figure per line. There is no CGST, SGST or IGST split.
- Amounts are in INR.
- The built-in font draws Latin text only. Other characters, including Hindi and the rupee sign, appear as "?".
- It carries the GSTINs and addresses on file. Set your address under **Settings** first; an order without a delivery address cannot be submitted.
