# ZatGo POS — Modules & Features

What the ZatGo POS app offers on a site, and to which cashier. Same model as VanSaleX
([vansalex_access.md](vansalex_access.md)): one POS build serves every site; the site decides, the server enforces what it can,
the app renders the rest. **Read *What the server enforces* and *Limits* before relying on a switch as a security control** — not
every key can be enforced on the server, and this page says which.

## Where it is set

- **Site-wide**: Desk → ZatGo POS → POS Settings → **Modules & Features** tab. One row per module or feature that has its own switch (discount, price change, split and credit follow the settings named below) with a
  "Where in the app" column. Unticked = the screen/button disappears from the app, and where the server can refuse it (tables
  below) it does. Rows cannot be added or deleted in the form: the catalog decides which rows exist.
- **Per cashier**: Desk → ZatGo POS → *Cashier Access (switch off per user)* (`POS User Access`, one record per user, found by its
  `user` field). A row can only switch a key **off** for that user; it never adds anything the site has not allowed. The record's
  *Enabled* box pauses the switch-offs; it does not block the cashier's login.
- `ZatGo POS Settings.config_version` goes up whenever a row changes, so support can tell configurations apart.

## Keys (`services/pos_access.py::CATALOG`)

| Kind | Keys | Notes |
|---|---|---|
| Module (page) | `dashboard orders floor kds catalog billing delivery inventory reports` | The old *Pages* ticks. A site upgraded to this keeps what it had: the row is seeded from the stored `page_<key>` tick (off when never ticked). The POS screen itself is always on and has no key. |
| Module | `customers` | Creating customers from the POS (picking one for a sale is part of the POS screen). Default on. |
| Feature, derived | `sell.discount` `sell.edit_rate` `sell.split_payment` `sell.credit_sale` | Mirror an existing ZatGo POS Settings value (Allow Discounts, Allow Price Change, Allow Split Payment, Allow Credit Sales) — no row, so there is still one place to change them. A cashier override can switch them off for one user. |
| Feature | `sell.card_payment` `sell.hold` `sell.print_a4` `sell.print_80mm` | Rows, default on. |

Adding a key: add it to `CATALOG` / `APP_LOCATION` in `pos_access.py`, add it to the `POS Access Override.access_key` options (a test
checks the list), mirror it in the app (`desktop/zatgo-pos/src/lib/access.ts`) and gate the endpoint / UI. New functionality defaults
**off** (fail-closed); `setup/ensure_pos_access.py` adds the row on migrate and never changes an existing row's on/off value.

## Effective rule

`site row on` **and** `not switched off for the user`. `effective()` returns `{modules, features, config_version}`, delivered as
`pos_settings.get` → `access`; the old `pages` block is still sent (derived from the page modules) for POS builds that predate
`access`. A missing `access` block makes the app behave as before.

## What the server enforces

The POS screen's own sale flow is never blocked by a module: the restaurant counter checkout calls `orders.create` + `billing.pay`,
the retail checkout `sale.create`. Modules gate the endpoints that belong only to their own screen (`@pos_access.gate(...)`; a
test lists every whitelisted `resto_pos` / `retail_pos` endpoint as gated or open, so a new endpoint cannot be forgotten):

| Key | Endpoints (answer 403 when off) |
|---|---|
| `orders` / `floor` / `kds` / `billing` | `resto_pos.orders.{list,add_item,update_item_qty,send,set_note,void}` need **any** of the four (the order screens share these); `tables.*` need `floor`; `kds_tickets.*` need `kds`; `billing.mark_billing` needs `billing`, `orders` or `floor` |
| `delivery` | `orders.give_to_delivery` (hands a delivery order to its courier) |
| `catalog` | `catalog.upsert`, `catalog.disable` (resto + retail) |
| `inventory` | `stock.list`, `stock.adjust` (resto + retail) |
| `dashboard` / `reports` | `dashboard.counts` needs either (the Reports page shows the same counts) |
| `customers` | `customers.upsert` (resto + retail) — the customers screen / "Create customer" button. Name and phone typed *into a sale* are part of the sale itself and are not blocked; recording a customer's VAT number goes through `customers.upsert`, so it needs this module |

Inside a sale the features are checked too — **online sales only** (see *Limits*):

| Key | Where | Refusal |
|---|---|---|
| `sell.discount` | `retail_pos.sale.create` with a discount | 417 |
| `sell.credit_sale` | `sale.create` with `method=credit` | 417 |
| `sell.split_payment` | `sale.create` with more than one payment row | 417 |
| `sell.card_payment` | `sale.create` paid by card / bank / wallet (any row), and `sale.collect` by any method but cash | 417 |

A retry of a sale that is already posted is **answered, not refused**, whatever moved in between (the first answer was lost). Only a
payment the first request never made — a credit sale paid by the retry, a payment that failed — is new money on that invoice, and is
held to the same switches as a sale (site *Allow Split Payment*, the cashier's split and card switches; cash has none).

**Why 417 and not 403.** The POS app treats a 403 as "my login is gone" and re-queues a retail sale as an *offline* sale, which skips
the online checks. A refusal inside a sale is therefore a plain validation error ("… is switched off for your account (ZatGo POS Settings →
Modules & Features, or your Cashier Access record)"), naming every feature the sale used, which the app shows and never retries. The site-level switches keep their old behaviour (Allow Discounts off: validation error; Allow Split
Payment / Allow Credit Sales off: 403), because those are not retried either.

**Open on purpose** (every cashier can call them): `orders.get` (the always-on Invoices hub re-opens a paid receipt through it),
`payments.list` (resto + retail: the Invoices hub), `sale.unpaid`, `sale.collect` by cash (an open credit invoice can still be settled
after the credit switch is turned off), `customers.list/balance`, `catalog.list/get/by_barcode`, the cash session, health. In
particular the **Reports and Dashboard switches hide those screens in the app; they do not stop a cashier from listing payments**
through `payments.list` — use ERPNext's own permissions (role / Payment Entry rules) to restrict that.

`sell.edit_rate`, `sell.hold`, `sell.print_a4` and `sell.print_80mm` are app-side only (price editing and held carts live on the
device; printing is local) — the server has nothing to refuse. The *Couriers* page is app-side too: it calls `api/v1/delivery/boys.*`,
which the Delivery product shares, so that stays under its own DocType permissions (only `orders.give_to_delivery` is gated).

**Outside the POS prefix, not gated by these switches** — the real control there is the role's DocType permissions:
`api/v1/sync.batch` (creates / updates / disables Items, opening stock and Customers for any user whose role may write them), the
shared accounting / warehouse endpoints (`api/v1/warehouse`, `accounting`), and ERPNext's own REST and Desk. Switching *Menu /
Products*, *Customers* or *Inventory* off hides the screen and stops the POS endpoints; it does not take Item / Customer / Stock
rights away from a role that has them.

## Limits (read before relying on a switch)

- **A retail sale sent as an offline sale is posted, not refused.** A sale rung up while the device had no connection is already
  paid and handed over; refusing it when it syncs would lose a real sale. The server cannot tell a real offline sale from one that
  merely *claims* to be (the `offline` record is sent by the client), so such a sale is posted **and a review entry "Switched off" is
  opened** (Desk → Offline Sale Issue) naming the cashier and the feature — a modified client can therefore get a discount or a
  card sale past a per-cashier switch, but not unseen. (Credit and split sales are never accepted offline.) A retry of a sale that
  is already posted is answered, not refused, whatever moved in between — except a payment the first request never made (see above;
  that check is skipped when the retry itself carries the offline marker).
- **The restaurant counter's `sell.*` switches are enforced by the app, not the server.** The counter replays an offline sale
  through the ordinary `orders.create` + `billing.pay` calls, which carry no offline marker, so the server cannot tell a late replay
  from a fresh sale; refusing there would drop sales. (That path never had a server-side discount / credit / split check.) So on the
  restaurant counter the `sell.*` payment/discount switches — site-wide and per cashier — hide the control in the app; on the retail
  `sale.create` they are also refused by the server.
- **A device follows a change at its next settings refresh**: on login, on reconnect and every *Snapshot Refresh (minutes)*
  (default 15). Until then an offline device works from the access it last saw; the server-side refusals above apply at once.
- **Per-cashier switch-offs and shared offline devices.** The device keeps ONE settings copy per site, the one fetched by whichever
  cashier last signed in online. A cashier who unlocks the device offline with a PIN gets that copy, so their own switch-offs apply
  offline only when they were the last to sign in online (a copy taken by a less-restricted cashier lets a restricted one do more until
  the next online sign-in). Retail sales made that way are posted when they sync (see the first point).
- **Kitchen display and the standalone Kitchen app.** `kds_tickets.*` is also what `mobile/flutter-kitchen` calls. On a site where
  *Kitchen display* is off, kitchen staff are refused there too: switch it on for the site and hide the KDS page from the cashiers
  who should not have it with a *Cashier Access* record (kitchen staff without a record are unaffected). A cashier with the switch-off
  cannot use the Kitchen app either, since both call the same endpoints.
- **Upgrading.** A site that never ticked a page now gets the server refusals the ticks only implied before (the endpoints answered
  any permitted user; the tick merely hid the screen). Sites that used those pages kept their ticks (the
  `keep_pages_for_restaurant_sites` patch), so their rows are seeded on. Check *Modules & Features* after an upgrade on a site whose
  other clients call `catalog.upsert`, `stock.*`, `dashboard.counts` or `customers.upsert` directly.

- **Rolling back to a release without Modules & Features.** The older release reads the nine hidden `page_<key>` ticks, which the
  settings form keeps equal to the page rows on every save (a site that never saved after the upgrade still has its original ticks,
  which is what its rows were seeded from). It knows nothing of the other keys or of *Cashier Access* records: every cashier gets the
  site's pages again, and the `POS Access` / `POS User Access` tables stay in the database untouched, to be read again by the next
  upgrade.

## Implementation notes

- **Rows are read straight from the child table** (`pos_access.site_rows`, one query), never through `frappe.get_doc("ZatGo POS
  Settings")`. A Single that was only partly stored (the `keep_pages_for_restaurant_sites` patch stores just the page ticks) has no
  `name` in `tabSingles`, and Frappe then loads it **without its child rows** — a plain `get_doc` / `get_cached_doc` would silently
  resolve every switch to its default. The Desk form loads by name and is not affected; tests that need the rows load the document the same way
  (`frappe.get_doc(SETTINGS, SETTINGS)`).
- **Per-cashier lookup** is one query on `POS User Access.user` (not the record name, which stays what it was if the User is renamed),
  returns nothing — no exception, no "not found" message in the response — for a cashier without a record, and answers "no
  switch-offs" while the tables do not exist yet (code deployed before `bench migrate`).
- **Seeding** (`setup/ensure_pos_access.py`) writes the missing rows straight into the child table, not through the settings form: a
  site whose single was only partly stored must not be able to fail its migrate on an unrelated form check. It also deletes the rows
  of keys the catalog no longer has (they would fail every save of the form) and leaves `config_version` alone — an absent row
  already resolved to the same default. It also collapses a second row of one key (the grid cannot delete rows).
- **Opening the form of a partly stored Single** shows the field defaults for everything that was never stored (`onload`), and a
  missing *Receipt Copies* counts as 1: otherwise opening and saving the form would store 0 over default-on settings (Allow
  Discounts, Allow Price Change, …), because Frappe reads an unstored Check as 0. Migrate goes one step further
  (`complete_stored_defaults`): for a Single that holds *some* values it stores the default of each numeric field nobody stored — the
  value the POS already resolves — so that a save by any other route (REST, `set_value`) cannot zero them either. A Single with
  nothing stored, and any value somebody stored, are left alone.
- **The grid keeps one row per key.** `cannot_add_rows` / `cannot_delete_rows` are grid properties, not DocField properties, so the
  form script (`zatgo_pos_settings.js`) sets them; and `_validate_access` puts back, with the value it had, any row a save dropped —
  a missing row would otherwise fall back to the default, which for a page ticked on a restaurant site is *on*. The "before" values come
  from the table (`site_rows`), not the loaded document, and `after_insert` removes the stale copies: `frappe.get_doc(SETTINGS)` on a
  partly stored Single is nameless, Frappe saves it as an INSERT that deletes nothing, and the rows would otherwise be doubled.

## The app (`desktop/zatgo-pos`)

`src/lib/access.ts` parses the block; `src/lib/offline/settings.ts` folds it into the settings the screens already read
(`allowDiscounts`, `allowCreditSales`, `allowSplitPayment`, `counter.allowPriceChange`, `pages`), so sidebar, routes and hubs follow
without per-screen code. New gates: card/bank method (`availableMethods`, the credit hub's bank button), Hold button and F6, the two
print buttons (sale success dialog, document preview; the receipt paper follows what is allowed), "Create customer" (customer
dialog, invoice checkout), "Add item" (needs the Menu / Products module). The card switch also applies to the restaurant till's picker and the Billing page; the
action bar and dashboard tiles follow the page switches, and Held follows *Hold sale*. A courier hand-off the server refuses after a paid
delivery sale does not fail the sale: the cashier gets a warning and hands it over from Orders.

## Tests

`tests/integration/test_pos_module_access.py` (seeding, stale rows, partly stored Single, derived keys, per-user override, server
refusal, endpoint classification, form defaults) and `test_pos_settings.py`; sale-level checks in `test_retail_pos.py`,
`test_retail_pos_credit.py`, `test_retail_pos_split.py` and `test_offline_sale.py` (417 not 403, replay after a switch moved, the
"Switched off" review entry); app side `src/lib/access.test.ts`.
