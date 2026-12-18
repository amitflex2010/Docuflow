# Comparison, evaluation and award

Once an RFQ closes, the buyer compares the submitted quotes, scores them, recommends who gets each line, and a second person approves it. Nothing is awarded by software or AI alone.

## RFQ states after closing

    closed --start evaluation--> evaluation --award approved--> awarded   (final)
      ^                              |
      +---------reopen (reason)------+

- **Start evaluation** needs at least one submitted quote. It pins each supplier's latest submitted version, ends any revision grant, and from then on no supplier can save, submit, attach or revise. Drafts are not included. The portal shows suppliers only "closed".
- **Reopen** needs a reason and is refused while a recommendation is waiting or approved. The next evaluation is a new one, with the current criteria and versions.
- A recommendation that is rejected or returned leaves the RFQ in `evaluation`.

## Comparison

Available once the RFQ has closed, never before. Only versions the suppliers submitted are shown.

- **Landed cost** is the version's frozen total: line amounts after discount, plus GST, plus freight, at the quantities quoted. The amount before tax is shown beside it, since a GST-registered buyer may reclaim the tax.
- A quote has **full coverage** when every RFQ line is priced, is not a no-bid, offers at least the quantity asked and uses the same unit. Flags say what is wrong: `not_quoted`, `no_bid`, `short_quantity`, `over_quantity`, `unit_mismatch`, `spec_unanswered` (nothing was written; the software does not judge an answer), `late_delivery` (today plus delivery days is after the date needed), `validity_expired`.
- **Lowest** on a line means the lowest cost per unit including tax, without freight, among offers that can be compared.
- **Last awarded** is the unit price after discount of the latest approved award of the same catalogue item in the same unit. Free-text lines have no history. Delivery and rejection records are not shown yet: they need goods receipts.

## Scores

Each organization sets its criteria and weights under Settings (1 to 8, weights adding to 100). The standard list is price 60, delivery 20, warranty 10, compliance and terms 10 (scored by hand). An evaluation keeps the list it started with.

Only quotes with full coverage that are still valid are scored. Points are out of 100, rounded to 2 decimals:

| Criterion | Points |
| --- | --- |
| price | lowest landed cost / this landed cost x 100 |
| delivery | (fewest days + 1) / (this quote's days + 1) x 100; a quote's days are the longest of its header and lines |
| warranty | months / longest months x 100; none is 0; if nobody gives any, everyone gets 100 |
| by hand | what the buyer enters, 0 to 100, with an optional note |

Total = sum of weight x points / 100. A total appears once every hand score is in; ranks appear once every scored quote has a total. Equal totals share a rank.

## Recommending and approving

- `awards.recommend` (owner, admin, purchase manager) chooses one supplier per line, or leaves a line out, and writes a justification. A supplier that did not rank first needs a second reason. Expired quotes and suppliers that are not active cannot be chosen.
- The award total is the chosen line amounts plus each winning supplier's quoted freight **in full**, even if it wins only some lines.
- The recommendation stores a snapshot of the criteria, scores and flags, and cannot be changed. One may be waiting at a time, and scores are frozen while it waits.
- **Approval** is by someone else, in the approvals inbox. The award needs `awards.approve` (owner, admin, purchase manager, finance approver), or `awards.approve_high` (owner, admin, finance approver) when the total is above the organization's limit (standard: 5,00,000) or a line's item category is listed. If nobody else could approve, the recommendation is refused. The level is fixed when the recommendation is made.
- Approval is refused if, by then, a recommended quote has expired or the supplier is no longer active. Reject or return need a reason.
- An approved award and its lines cannot be changed by the application. [Purchase orders](po-states.md) are made from them.

An organization with only one person who may approve awards cannot complete one.

## What suppliers are told

Only after approval, each supplier that quoted is marked selected or not selected and sees only its own result in the portal. The selected one is emailed; the others are emailed unless the organization turns that off. Neither email names another supplier or a price.

## AI notes

On request, the finished comparison is sent to OpenAI (response storage off) and returns short statements about the trade-offs. Suppliers are called S1, S2 and so on. Each statement must name the fields it rests on, and every figure in it must be in those fields, or code removes it. The notes never change a score and do not choose a supplier. At most 5 per evaluation; the same comparison is not sent twice.

**What leaves your machine:** competing suppliers' prices, terms and scores, your line descriptions and specifications, and the free text suppliers wrote (notes, payment terms, specification answers), which may contain their names. Names, addresses and ids are not sent otherwise.

A code check cannot tell whether a sentence with correct figures draws a fair conclusion. Read it against the table.
