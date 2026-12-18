# RFQ, invitation and supplier portal

## RFQ

    draft --publish--> published --close (or deadline passes)--> closed --> evaluation --> awarded   (award-states.md)
      |                    |
      +------cancel--------+--> cancelled   (final)

- An RFQ is made from an **approved** requisition: pick the lines to ask about (all by default). Lines are copied, so later edits to the requisition do not change what suppliers were asked. The same requisition line may appear in several RFQs.
- Only `draft` can be edited, and only by people with `rfqs.manage`. Each edit raises `version`; saving with an old version is refused.
- **Publish** needs at least one line, at least one invited supplier, a deadline in the future (organization time zone) and a requisition that is still approved. Every invited supplier must be `active` and its chosen contact must have an email. The number (`RFQ-2026-27-0001`) is taken at publish, so abandoned drafts leave no gaps. Publishing twice (a double click) is refused the second time.
- **Close** is manual, or automatic once the deadline passes (checked every 5 minutes; the portal shows it closed immediately). Closing is idempotent and recorded once, with `by: deadline` when automatic.
- **Cancel** is allowed from `draft` and `published`. A cancelled RFQ shows suppliers only its header; its lines, files and terms are withdrawn.

## Invitation (one per supplier per RFQ)

    invited --supplier opens it--> viewed --> responded   (a submitted quote: see quote-states.md)
        \______________\__________> declined

- `viewed` is set when the supplier opens the RFQ. A supplier cannot set `responded` itself; submitting a quote does (see `quote-states.md`).
- One **reminder** email goes to each supplier that has not responded or declined, in the last 24 hours before the deadline. It is claimed before it is sent, so it is sent at most once; a failed one is logged as `reminder_failed` and not retried. None are sent for closed or cancelled RFQs.
- Delivery outcomes (`email_sent`, `email_failed`, `reminder_sent`, `reminder_failed`) are recorded in the RFQ's events. Neither events nor application logs contain email addresses.

## Who sees what

| Who | RFQs |
| --- | --- |
| owner, admin | read and manage |
| purchase_executive, purchase_manager | read and manage |
| auditor | read only |
| requester, department_head | none |
| a supplier | only RFQs addressed to it, once published, in the portal |

## Supplier portal

- Suppliers sign in at `/portal`. An address with no account gets a **single-use link** in the invitation email (`/portal/accept?token=…`), valid 7 days or until two days after the deadline, whichever is later. Opening it asks for a name and a password.
- One login per email address, across the whole system. An address that already belongs to another supplier's account is not emailed; the RFQ event says `address_in_use_elsewhere`. Choose another contact.
- Supplier sessions are separate from internal ones (own table, own cookie `docuflow_supplier_session`). Each kind of cookie is refused by the other side's routes.
- Failed sign-ins are limited to 10 per address per 15 minutes, with the same message as a wrong password.
- The portal connects to the database as its own role, `docuflow_supplier`. It has **no access** to requisitions, other suppliers, users or sessions, and reads only the columns of the RFQ tables it needs (a test lists every privilege). Row-level security limits it to invitations of its own supplier.

## Setting up the supplier role

New installs create the role automatically. Add `DB_SUPPLIER_PASSWORD` to `.env` (see `.env.example`). On an **existing** database volume, create the role once before starting the new version, with the same password:

    docker compose exec -T db sh -c 'psql -U postgres -v pw="$DB_SUPPLIER_PASSWORD" -d docuflow -f -' <<'SQL'
    CREATE ROLE docuflow_supplier LOGIN PASSWORD :'pw' NOSUPERUSER NOBYPASSRLS;
    GRANT CONNECT ON DATABASE docuflow TO docuflow_supplier;
    GRANT USAGE ON SCHEMA public TO docuflow_supplier;
    SQL

The migration stops with a clear message if the role is missing. Repeat for `docuflow_test` if you run the tests.
