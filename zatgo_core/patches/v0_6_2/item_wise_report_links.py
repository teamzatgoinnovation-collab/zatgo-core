"""Point the module workspaces' item-wise report links at the invoice-based registers.

ERPNext's "Item-wise ... History" reports read orders only, so a site that invoices directly sees an empty report. A
workspace is the site's once created (services/module_workspaces.py), so changing the spec alone would not reach it.
The sidebars are rebuilt from the workspaces later in the same migrate (ensure_core_desk)."""

from __future__ import annotations

import frappe

# (workspace, order-based report, invoice-based report, order DocType)
LINKS = (
    ("ZatGo Sales", "Item-wise Sales History", "Item-wise Sales Register", "Sales Order"),
    ("ZatGo Purchase", "Item-wise Purchase History", "Item-wise Purchase Register", "Purchase Order"),
)


def execute() -> None:
    for link in LINKS:
        repoint(*link)


def repoint(workspace: str, history: str, register: str, order: str) -> bool:
    """Without submitted orders the history report is empty: the register takes its place. With orders it shows data
    (and may be open to more roles than the register), so the register is added next to it. A workspace whose
    administrator already removed the history link is left alone."""
    if not (frappe.db.exists("Workspace", workspace) and frappe.db.exists("Report", register)):
        return False
    ws = frappe.get_doc("Workspace", workspace)
    rows = list(ws.links)
    at = next((i for i, r in enumerate(rows) if r.type == "Link" and r.link_type == "Report" and r.link_to == history), None)
    if at is None:
        return False
    has_register = any(r.type == "Link" and r.link_type == "Report" and r.link_to == register for r in rows)
    has_orders = bool(frappe.db.exists(order, {"docstatus": 1}))
    if has_orders and has_register:
        return False

    card = next((r for r in reversed(rows[:at]) if r.type == "Card Break"), None)
    ref_doctype = frappe.db.get_value("Report", register, "ref_doctype")
    if has_orders:
        new = ws.append("links", {"type": "Link", "label": register, "link_type": "Report", "link_to": register,
                                  "report_ref_doctype": ref_doctype, "is_query_report": 1, "hidden": 0, "onboard": 0})
        ws.links.remove(new)
        ws.links.insert(at + 1, new)
    elif has_register:
        ws.links.remove(rows[at])
    else:
        rows[at].update({"label": register, "link_to": register, "report_ref_doctype": ref_doctype, "is_query_report": 1})
    for i, row in enumerate(ws.links, 1):
        row.idx = i
    if card is not None and card.link_count and (has_orders or has_register):
        card.link_count += 1 if has_orders else -1
    ws.flags.ignore_links = True
    ws.save(ignore_permissions=True)
    return True
