# Requisition and supplier states

## Requisition

    draft --submit--> submitted --approve--> approved   (ready for an RFQ)
      |                  |  \--reject-----> rejected    (final)
      |                  \----return------> returned --edit, submit--> submitted
      \--cancel--> cancelled   (also from returned)

- Only the requester edits, submits or cancels, and only in `draft` or `returned`.
- The number (`PR-2026-27-0001`) is taken at the first submit, so abandoned drafts leave no gaps. A resubmitted requisition keeps its number and gets a new approval.
- Submitting needs at least one line, a needed-by date that is not in the past (in the organization's time zone), and someone other than the requester who can approve.
- Each edit raises `version`; saving with an old version is refused so two people cannot overwrite each other.

## Who approves

The department head, when they are not the requester, still belong to the organization and still hold `requisitions.approve`. Otherwise any other holder of `requisitions.approve`. Nobody approves their own requisition, whatever roles they hold. Rejecting or returning needs a reason. The permission is checked again at the moment of the decision.

## Who sees a requisition

The requester, the head of its department, and anyone with `requisitions.read_all` (owner, admin, purchasing, auditor). Everyone else gets "not found". Comments and attachments follow the same rule.

## Supplier

    pending --> active <--> on_hold
                  |            |
                  +--> blocked <+   (blocked --> active)
    any non-final status --> archived   (final)

A reason is required for `on_hold`, `blocked` and `archived`. Only `active` suppliers will be selectable in Sprint 3. An archived supplier cannot be edited.
