"""The "ZatGo Cash & Bank" Desk workspace: created once (then the site's), its summary block refreshed from
templates/cash_bank_summary on every migrate, its sidebar built like the other module workspaces."""

from __future__ import annotations

import json
import os

import frappe

APP = "zatgo_core"
NAME = "ZatGo Cash & Bank"
ICON = "accounting"
BLOCK_NAME = "ZatGo Cash & Bank Summary"
ROLES = ("ZatGo Cashier", "Accounts User", "Accounts Manager", "System Manager")

SHORTCUTS = (
    ("New Receipt", "ZatGo Receipt", "New"), ("New Payment", "ZatGo Payment", "New"),
    ("Internal Transfer", "ZatGo Internal Transfer", "New"),
)
SECTIONS = (
    ("Transactions", "file", (("DocType", "Receipt History", "ZatGo Receipt"), ("DocType", "Payment History", "ZatGo Payment"),
                              ("DocType", "Internal Transfers", "ZatGo Internal Transfer"))),
    ("Books", "table", (("Page", "Cash Book", "zg-cash-book"), ("Page", "Bank Book", "zg-bank-book"),
                        ("Report", "Account Balances", "Trial Balance"))),
    ("Setup", "setting", (("DocType", "Receipt & Payment Categories", "ZatGo Transaction Category"),)),
)


def app_dict() -> dict:
    return {"key": "zatgo_cash_bank", "label": NAME, "icon": ICON, "workspaces": (NAME,), "settings": (),
            "overview_label": "Home", "group_icons": {label: icon for label, icon, _i in SECTIONS}}


def ensure_block() -> None:
    folder = os.path.join(frappe.get_app_path(APP), "templates", "cash_bank_summary")
    parts = {}
    for key, name in (("html", "block.html"), ("script", "block.js"), ("style", "block.css")):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            parts[key] = f.read()
    if frappe.db.exists("Custom HTML Block", BLOCK_NAME):
        doc = frappe.get_doc("Custom HTML Block", BLOCK_NAME)
        if any(doc.get(k) != v for k, v in parts.items()):
            doc.update(parts)
            doc.save(ignore_permissions=True)
        return
    frappe.get_doc({"doctype": "Custom HTML Block", "name": BLOCK_NAME, "private": 0, **parts}).insert(ignore_permissions=True)


def _links() -> list[tuple[str, str, list[dict]]]:
    cards = []
    for label, icon, items in SECTIONS:
        rows = []
        for kind, item_label, target in items:
            if not frappe.db.exists(kind, target):
                continue
            row = {"link_type": kind, "label": item_label, "link_to": target}
            if kind == "Report":
                ref = frappe.db.get_value("Report", target, ["ref_doctype", "report_type"], as_dict=True)
                row.update(report_ref_doctype=ref.ref_doctype, is_query_report=1 if ref.report_type != "Report Builder" else 0)
            rows.append(row)
        if rows:
            cards.append((label, icon, rows))
    return cards


def workspace_doc() -> dict:
    cards = _links()
    content = [{"id": "zcb_h", "type": "header", "data": {"text": f'<span class="h4"><b>{NAME}</b></span>', "col": 12}},
               {"id": "zcb_blk", "type": "custom_block", "data": {"custom_block_name": BLOCK_NAME, "col": 12}}]
    content += [{"id": f"zcb_q{i}", "type": "shortcut", "data": {"shortcut_name": label, "col": 3}}
                for i, (label, _dt, _v) in enumerate(SHORTCUTS)]
    content += [{"id": "zcb_sp", "type": "spacer", "data": {"col": 12}}]
    content += [{"id": f"zcb_c{i}", "type": "card", "data": {"card_name": label, "col": 4}} for i, (label, _i, _r) in enumerate(cards)]
    links = []
    for label, _icon, rows in cards:
        links.append({"type": "Card Break", "label": label, "link_count": len(rows), "hidden": 0, "onboard": 0})
        links += [{"type": "Link", "hidden": 0, "onboard": 0, "link_count": 0, "dependencies": "", **r} for r in rows]
    return {
        "doctype": "Workspace", "name": NAME, "label": NAME, "title": NAME, "icon": ICON, "public": 1, "is_hidden": 0,
        "content": json.dumps(content), "links": links,
        "shortcuts": [{"label": label, "type": "DocType", "link_to": dt, "doc_view": view} for label, dt, view in SHORTCUTS],
        "custom_blocks": [{"doctype": "Workspace Custom Block", "custom_block_name": BLOCK_NAME, "label": BLOCK_NAME}],
        "roles": [{"role": r} for r in ROLES if frappe.db.exists("Role", r)],
    }


def sync() -> None:
    """Idempotent. The Workspace is created once; the block follows the app."""
    if not frappe.db.exists("DocType", "ZatGo Receipt"):
        return
    from zatgo_core.services import app_sidebar

    ensure_block()
    if not frappe.db.exists("Workspace", NAME):
        ws = frappe.get_doc(workspace_doc())
        ws.flags.ignore_links = True
        ws.insert(ignore_permissions=True)
    app_sidebar._sync_one(app_dict(), True)
    if not frappe.db.exists("Desktop Icon", NAME):
        icon = frappe.get_doc({"doctype": "Desktop Icon", "label": NAME, "app": APP, "icon_type": "Link",
                               "link_type": "Workspace Sidebar", "link_to": NAME, "icon": ICON, "standard": 0, "hidden": 0,
                               "roles": [{"role": r} for r in ROLES if frappe.db.exists("Role", r)]})
        icon.flags.ignore_links = True
        icon.insert(ignore_permissions=True)
