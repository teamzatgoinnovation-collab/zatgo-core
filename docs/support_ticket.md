# Help menu and Support Ticket

Help is in two places: a **"?" button at the right end of every page header** (this Desk has no top navbar; the page header
is the top bar), and the user menu (bottom of the sidebar, SaaS theme). Both list the same items; the button works with the
theme on or off (`public/js/zg_support_ticket.js`, `mount_help_button`).

The Desk user menu (bottom of the sidebar) has a **Help** section. It lists *Navbar Settings -> Help Dropdown*, so what an
administrator edits there shows up in the menu on every site, with the SaaS theme on or off.

| Item | Where it comes from |
|---|---|
| About, Keyboard Shortcuts, System Health, Frappe Support | Frappe (`standard_help_items`) |
| ERPNext Documentation | `hooks.py` `standard_help_items` (opens docs.erpnext.com in a new tab) |
| Support Ticket | `hooks.py` `standard_help_items` -> `zatgo_core.support.open_ticket_dialog()` |

`standard_help_items` are copied into Navbar Settings by `bench migrate` (Frappe's `sync_standard_items`). Hooks are cached:
on a running bench `bench clear-cache` first, or the new items are not seen.

## Support Ticket

`public/js/zg_support_ticket.js` (always loaded, `services/ui_apps.py`) opens a dialog (subject, priority, what happened) and
POSTs to `zatgo_core.api.v1.support.create_ticket` -> `services/support_ticket.py`.

- The ticket is a native ERPNext **Issue**, so it appears in *ZatGo Service -> Issue* and follows the site's SLA, assignment and reports.
- `raised_by` is always the signed-in user; the caller cannot choose it. Guests are refused. Subject and description are
  stripped of markup and length-limited; priority outside Low / Medium / High becomes Medium.
- The insert skips the Issue DocType permission check (`ignore_permissions`) because ordinary Desk users cannot create Issues;
  it is safe only because of the rules above. Do not widen this function.
- A repeated `client_id` (one per opened dialog) returns the ticket already created, so a double click never makes two.
- POST only. Licensing decision: `licensing/api_coverage.NOT_LICENSED` (a user's own help request; the Issue still passes the
  document gate).

Tests: `tests/integration/test_support_ticket.py`.
