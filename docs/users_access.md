# Users & Access (Desk page `zg-users-access`)

One page where a client administrator manages who can do what, without ERPNext's per-DocType permission matrix.
Open it from **ZatGo Settings → Users and Access → Users & Access** or **ZatGo ERP → Settings**.

## What a person can be given
1. **Role**: a ready persona (ZatGo ERP, Sales, Sales manager, Purchases, Storekeeper, Storekeeper own store, Accountant). Stored as the
   person's native **Role Profile**.
2. **Screens**: switch the working roles one by one (Sales, Purchases, Stock, Accounts, ZatGo ERP workspace). A *live preview* lists what
   they will find in ZatGo ERP. Changing a switch makes the person **Custom**: the Role Profile is removed and the roles are stored
   directly (Frappe resets a user's roles to the profile's on every save, so both cannot be combined).
3. **Limits** (optional): companies, warehouses, item groups, customers, stored as ordinary **User Permissions** (apply to all DocTypes).
4. **Enable / disable** a person. Nothing is deleted.

## Who may use it, and what it will refuse (server side, `services/access_admin.py`)
- Users with the role **ZatGo Access Manager** (a client administrator) or a System Manager. Only a System Manager can make someone an
  Access Manager ("Let this person manage access").
- Only roles in the code allow-list `ASSIGNABLE_ROLES` can be given. System Manager, Administrator, ZatGo admin roles and Access
  Manager can never be given from the page. The list is built from code, so editing a Role Profile in Desk cannot widen it.
- A person whose roles include anything outside the managed set (a System Manager, an ERPNext manager) is changed in the User form,
  not here. Nobody can change themselves or Administrator. A person cannot be left without any role.
- New or re-enabled users count against the licence's user limit (`licensing/gate.py` runs on every User save).

## Not yet
Finer screen roles (separate rights for Payments, Reports, Settings view) are not built: each switch is one ERPNext working role.
The page text is English; it is not in the translation CSVs.

API: `zatgo_core.api.v1.access.*` (reads GET, writes POST). Tests: `tests/integration/test_users_access.py`.
