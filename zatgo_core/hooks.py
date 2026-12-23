"""Frappe hooks for ZatGo Core.

Platform hub: whitelist RPC, settings DocTypes, registry, ERPNext
extensions. Also carries what used to be separate apps, each switched per
site in ZatGo System Settings: the SaaS Desk theme + login page, the language
switcher and the VanSaleX web page (services/ui_apps.py), and the Chat AI,
Tracker and ZatGo Space modules (services/bundled_apps.py).
Keep invasive overrides rare.
"""

app_name = "zatgo_core"
app_title = "ZatGo"
app_publisher = "ZatGo Innovation"
app_description = (
    "ZatGo Core — platform settings, feature flags, integrations, "
    "security, and client RPC hub for Flutter / Electron / Web"
)
app_email = "engineering@zatgo.local"
app_license = "mit"
app_version = "1.0.0"

required_apps = ["erpnext"]

before_install = "zatgo_core.install.before_install"
after_install = "zatgo_core.install.after_install"
after_migrate = "zatgo_core.install.after_migrate"
before_uninstall = "zatgo_core.install.before_uninstall"

boot_session = "zatgo_core.events.boot.boot_session"

# SaaS theme / language switcher, switched on per site in ZatGo System Settings
# (services/ui_apps.py) -- deliberately not app_include_css/js, which would
# load them on every site.
before_request = [
    # Trial over / subscription lapsed -> write endpoints answer 403 (services/subscription_gate.py).
    "zatgo_core.services.subscription_gate.gate_requests",
    # Whitelisted methods of switched-off apps (bundled modules, VanSaleX) -> 404.
    "zatgo_core.services.app_gate.gate_api",
    # Whitelisted methods of switched-off industries -> 404.
    "zatgo_core.industries.gate.gate_industry_api",
    "zatgo_core.services.ui_apps.add_desk_includes",
]
page_renderer = ["zatgo_core.services.ui_apps.ThemedLoginPage"]

# Desk Help menu (Navbar Settings > Help Dropdown, synced on migrate next to Frappe's own About / Keyboard Shortcuts).
standard_help_items = [
    {
        "item_label": "ERPNext Documentation",
        "item_type": "Route",
        "route": "https://docs.erpnext.com/docs/user/manual/en/introduction",
        "is_standard": 1,
    },
    {
        "item_label": "Support Ticket",
        "item_type": "Action",
        "action": "zatgo_core.support.open_ticket_dialog()",
        "is_standard": 1,
    },
]

# Payment Type (Cash/Credit) UX hint -- purely visual, see the files themselves.
doctype_js = {
    "Sales Invoice": ["public/js/sales_invoice.js", "public/js/default_source_warehouse.js"],
    "Sales Order": "public/js/default_source_warehouse.js",
    "Delivery Note": "public/js/default_source_warehouse.js",
    "Purchase Receipt": "public/js/default_source_warehouse.js",
    "Purchase Invoice": "public/js/purchase_invoice.js",
    "Payment Entry": "public/js/payment_entry.js",
    "Mode of Payment": "public/js/mode_of_payment.js",
    "Journal Entry": "public/js/journal_entry.js",
    # Link from Document Naming to the user-wise Sales Invoice series page.
    "Selling Settings": "public/js/selling_settings.js",
}

# Stock Summary page: Company filter + only warehouses holding stock.
page_js = {"stock-balance": "public/js/stock_balance.js"}

# Exposes tlv_to_png_data_uri() to print-format Jinja templates. Calling it
# via frappe.get_attr(...) from inside a template works under bench execute
# but is blocked by the sandboxed Jinja environment print formats actually
# render in (frappe.www.printview) — the standard fix is a real jinja method.
jinja = {
    "methods": [
        "zatgo_core.services.zatca_qr.tlv_to_png_data_uri",
        "zatgo_core.services.zatca_qr.zatca_qr_data_uri",
        "zatgo_core.services.print_tracking.get_copy_label",
        "zatgo_core.services.print_helpers.get_party_default_address",
    ],
}

doc_events = {
    # A Workspace saved in Desk (a DocType / Page / Report added to ZatGo ERP or an app) -> its sidebar follows at once.
    "Workspace": {"on_update": "zatgo_core.services.app_sidebar.on_workspace_update"},
    "Account": {
        "before_insert": "zatgo_core.events.account_category.inherit_account_category",
    },
    "Company": {
        "after_insert": "zatgo_core.events.company.on_company_update",
        # The second handler ends the licence gate's cascade for the records Company.on_update creates.
        "on_update": ["zatgo_core.events.company.on_company_update", "zatgo_core.licensing.gate.end_cascade"],
    },
    "Sales Invoice": {
        "before_insert": [
            "zatgo_core.services.vansalex_access.check_doc_access",
            "zatgo_core.events.sales_invoice_naming.set_naming_series",
        ],
        "before_validate": "zatgo_core.events.default_source_warehouse.set_source_warehouse",
        "validate": [
            "zatgo_core.events.print_fields.populate_print_fields",
            "zatgo_core.services.payment_allocation.validate_sales_invoice",
            # Warehouses a field user may sell from, once ERPNext has filled them in.
            "zatgo_core.services.vansalex_access.check_doc_access",
        ],
        "on_submit": [
            "zatgo_core.events.sales_invoice_payment.on_submit",
            # MyBis invoice alerts: only acts when the mybis switch is on; never raises.
            "zatgo_core.services.mybis.invoice_alerts.on_submit",
        ],
        "before_cancel": "zatgo_core.events.sales_invoice_payment.before_cancel",
    },
    "Purchase Invoice": {
        "before_insert": [
            "zatgo_core.services.vansalex_access.check_doc_access",
            "zatgo_core.events.return_naming.sync_naming_series",
        ],
        "on_submit": [
            "zatgo_core.events.purchase_invoice_payment.on_submit",
            "zatgo_core.services.mybis.invoice_alerts.on_submit",
        ],
        "before_cancel": "zatgo_core.events.purchase_invoice_payment.before_cancel",
    },
    # Multi-method / multi-account payment allocation -- see
    # services/payment_allocation.py and the extend_doctype_class below.
    "Payment Entry": {
        "before_insert": "zatgo_core.services.vansalex_access.check_doc_access",
        "before_validate": [
            "zatgo_core.services.payment_allocation.prepare_payment_entry",
            # A narration the user writes is kept (services/narration.py).
            "zatgo_core.services.narration.keep_user_narration",
        ],
        "validate": [
            "zatgo_core.services.payment_allocation.validate_payment_entry",
            # Pay / Internal Transfer are closed to field users (edits included).
            "zatgo_core.services.vansalex_access.check_doc_access",
        ],
    },
    # VanSaleX Modules & Features backstop for field users on any entry
    # point (services/vansalex_access.py); Sales Invoice / Payment Entry above.
    "Sales Order": {
        "before_insert": "zatgo_core.services.vansalex_access.check_doc_access",
        "before_validate": "zatgo_core.events.default_source_warehouse.set_source_warehouse",
        "validate": "zatgo_core.services.vansalex_access.check_doc_access",
    },
    # Field users: transfers / write-offs only, per services/vansalex_stock_rules.py
    # (insert, save and submit -- also a draft someone else made).
    "Stock Entry": {
        "validate": "zatgo_core.services.vansalex_access.check_doc_access",
        "before_submit": "zatgo_core.services.vansalex_access.check_doc_access",
    },
    "Delivery Note": {"before_validate": "zatgo_core.events.default_source_warehouse.set_source_warehouse"},
    # "Set Accepted Warehouse"; Rejected Warehouse is deliberately left empty.
    "Purchase Receipt": {"before_validate": "zatgo_core.events.default_source_warehouse.set_source_warehouse"},
    "Purchase Order": {"before_insert": "zatgo_core.services.vansalex_access.check_doc_access"},
    # before_save: create AND edit (the app edits through the shared
    # accounting.customers / warehouse.items endpoints).
    "Customer": {"before_save": "zatgo_core.services.vansalex_access.check_doc_access"},
    "Item": {"before_save": "zatgo_core.services.vansalex_access.check_doc_access"},
    "Journal Entry": {"before_validate": "zatgo_core.services.narration.keep_user_narration"},
    "Mode of Payment": {
        "validate": "zatgo_core.services.payment_allocation.validate_mode_of_payment",
    },
    # Chat AI (bundled module): on every doctype, but returns at once on
    # sites where it is switched off (services/bundled_apps.py).
    "*": {
        # Read-only site (subscription_gate): every document write is refused, ignore_permissions or not.
        "before_insert": "zatgo_core.services.subscription_gate.enforce_doc_write",
        "before_save": "zatgo_core.services.subscription_gate.enforce_doc_write",
        "validate": [
            "zatgo_core.services.subscription_gate.enforce_doc_write",
            # Licence (licensing/gate.py): writes the site's licence does not include. Inert until licensed.
            "zatgo_core.licensing.gate.enforce_doc_write",
        ],
        "on_trash": [
            "zatgo_core.services.subscription_gate.enforce_doc_write",
            "zatgo_core.licensing.gate.enforce_doc_write",
        ],
        "before_submit": "zatgo_core.services.subscription_gate.enforce_doc_write",
        "before_cancel": "zatgo_core.services.subscription_gate.enforce_doc_write",
        "before_update_after_submit": [
            "zatgo_core.services.subscription_gate.enforce_doc_write",
            "zatgo_core.licensing.gate.enforce_doc_write",
        ],
        "after_insert": "zatgo_core.services.bundled_apps.chat_ai_after_insert",
        "on_update": "zatgo_core.services.bundled_apps.chat_ai_on_update",
        "on_submit": "zatgo_core.services.bundled_apps.chat_ai_on_submit",
        "on_cancel": "zatgo_core.services.bundled_apps.chat_ai_on_cancel",
    },
}

# Duplicate Prevention (services/duplicate): one validate hook on every DocType it can have a rule for. It
# returns at once where the app is switched off or the DocType has no enabled rule. Appended, never replacing,
# so the handlers above keep running.
DUPLICATE_PREVENTION_DOCTYPES = (
    "Item", "Customer", "Supplier", "Employee", "Contact", "Address", "Warehouse", "Account", "UOM", "Brand",
    "Manufacturer", "Sales Partner", "Territory", "Lead", "Opportunity", "Purchase Invoice", "Sales Invoice",
)
for _dt in DUPLICATE_PREVENTION_DOCTYPES:
    _handlers = doc_events.setdefault(_dt, {}).get("validate", [])
    doc_events[_dt]["validate"] = [
        *([_handlers] if isinstance(_handlers, str) else _handlers),
        "zatgo_core.services.duplicate.enforcement.validate_document",
    ]

# Mixins (Frappe v16) layered over ERPNext's classes -- and over hrms's
# Payment Entry override -- rather than replacing them. Sales Invoice: keep
# an allowed payment-row account instead of resetting it to the mode default.
# Payment Entry: split the bank-side GL line across Payment Details rows.
extend_doctype_class = {
    "Sales Invoice": "zatgo_core.overrides.sales_invoice.ZatGoSalesInvoice",
    "Payment Entry": "zatgo_core.overrides.payment_entry.ZatGoPaymentEntry",
}

scheduler_events = {
    "all": [
        "zatgo_core.services.bundled_apps.chat_ai_all",
    ],
    "hourly": [
        "zatgo_core.services.bundled_apps.chat_ai_hourly",
        # MyBis daily report: acts only at the configured hour and when the mybis switch is on.
        "zatgo_core.services.mybis.daily_report.send_due",
    ],
    "daily": [
        "zatgo_core.services.jobs.daily",
        "zatgo_core.services.bundled_apps.chat_ai_daily",
    ],
}

permission_query_conditions = {
    "ZatGo Delivery Stop": "zatgo_core.permissions.delivery_scope.stop_query",
    "Company Settings": "zatgo_core.permissions.company_scope.company_permission_query",
    # Push tokens and preferences belong to their user (permissions/owner_scope.py).
    "Device Token": "zatgo_core.permissions.owner_scope.device_token_query",
    "User Preferences": "zatgo_core.permissions.owner_scope.user_preferences_query",
    # Tracker (bundled module): no extra condition where it is switched off.
    "Project": "zatgo_core.services.bundled_apps.tracker_project_query",
    "Task": "zatgo_core.services.bundled_apps.tracker_task_query",
    "Issue": "zatgo_core.services.bundled_apps.tracker_issue_query",
    "Timesheet": "zatgo_core.services.bundled_apps.tracker_timesheet_query",
    "Tracker Activity Session": "zatgo_core.services.bundled_apps.tracker_activity_session_query",
    # Chat AI: each user sees only their own conversations (managers see all).
    "AI Chat Session": "zatgo_core.chat_ai.permissions.query_ai_chat_session",
    "AI Chat Memory": "zatgo_core.chat_ai.permissions.query_ai_chat_memory",
    "AI Artifact": "zatgo_core.chat_ai.permissions.query_ai_artifact",
    "AI Tool Log": "zatgo_core.chat_ai.permissions.query_ai_tool_log",
    "AI Usage Daily": "zatgo_core.chat_ai.permissions.query_ai_usage_daily",
    "AI Chat Message": "zatgo_core.chat_ai.permissions.query_ai_chat_message",
    "AI Conversation Summary": "zatgo_core.chat_ai.permissions.query_ai_conversation_summary",
    "AI Attachment": "zatgo_core.chat_ai.permissions.query_ai_attachment",
    "AI Scheduled Task": "zatgo_core.chat_ai.permissions.query_ai_scheduled_task",
    # Bundled modules' own DocTypes: no rows where the module is switched off.
    "*": [
        "zatgo_core.services.bundled_apps.module_query_conditions",
        # Industries' own DocTypes: no rows where the industry is off.
        "zatgo_core.industries.gate.industry_query_conditions",
    ],
}

# Tracker (bundled module): no objection (True) where it is switched off --
# never None, which Frappe reads as a denial.
has_permission = {
    "ZatGo Delivery Stop": "zatgo_core.permissions.delivery_scope.stop_has_permission",
    "Device Token": "zatgo_core.permissions.owner_scope.device_token_has_permission",
    "User Preferences": "zatgo_core.permissions.owner_scope.user_preferences_has_permission",
    "Project": "zatgo_core.services.bundled_apps.tracker_project_has_permission",
    "Task": "zatgo_core.services.bundled_apps.tracker_task_has_permission",
    "Issue": "zatgo_core.services.bundled_apps.tracker_issue_has_permission",
    "Timesheet": "zatgo_core.services.bundled_apps.tracker_timesheet_has_permission",
    "Tracker Activity Session": "zatgo_core.services.bundled_apps.tracker_activity_session_has_permission",
    # Chat AI: owner scoping (managers bypass); True otherwise, never None.
    "AI Chat Session": "zatgo_core.chat_ai.permissions.perm_ai_chat_session",
    "AI Chat Memory": "zatgo_core.chat_ai.permissions.perm_ai_chat_memory",
    "AI Artifact": "zatgo_core.chat_ai.permissions.perm_ai_artifact",
    "AI Tool Log": "zatgo_core.chat_ai.permissions.perm_ai_tool_log",
    "AI Usage Daily": "zatgo_core.chat_ai.permissions.perm_ai_usage_daily",
    "AI Chat Message": "zatgo_core.chat_ai.permissions.perm_ai_chat_message",
    "AI Conversation Summary": "zatgo_core.chat_ai.permissions.perm_ai_conversation_summary",
    "AI Attachment": "zatgo_core.chat_ai.permissions.perm_ai_attachment",
    "AI Scheduled Task": "zatgo_core.chat_ai.permissions.perm_ai_scheduled_task",
    # Bundled modules' own DocTypes: nobody's where the module is switched off.
    "*": [
        # True unless this is a write on a read-only (trial over) site.
        "zatgo_core.services.subscription_gate.doc_has_permission",
        # True unless the site's licence does not include this write (licensing/gate.py; inert until licensed).
        "zatgo_core.licensing.gate.doc_has_permission",
        "zatgo_core.services.module_settings.doc_has_permission",
        "zatgo_core.services.bundled_apps.module_doc_has_permission",
        # Industries' own DocTypes: nobody's where the industry is off.
        "zatgo_core.industries.gate.industry_doc_has_permission",
    ],
}

# Old method paths of the merged apps (chat_ai.*, tracker.*, zatgo_space.*)
# -> zatgo_core.<module>.*, for clients built against the old apps.
from zatgo_core.compat_methods import OLD_METHOD_PATHS  # noqa: E402

# Old app method paths + the IFRS Report Template switch on query reports (services/report_templates.py).
override_whitelisted_methods = {
    **OLD_METHOD_PATHS,
    # User-wise Sales Invoice print format (services/sales_invoice_print.py).
    "frappe.www.printview.get_html_and_style": "zatgo_core.overrides.print_entry.get_html_and_style",
    "frappe.utils.print_format.download_pdf": "zatgo_core.overrides.print_entry.download_pdf",
    "frappe.desk.query_report.run": "zatgo_core.overrides.query_report.run",
    "frappe.desk.query_report.export_query": "zatgo_core.overrides.query_report.export_query",
    # Link fields also find records by tax ID / phone / e-mail / barcode (services/duplicate/link_search.py).
    "frappe.desk.search.search_link": "zatgo_core.services.duplicate.link_search.search_link",
}



fixtures = [
    {
        "dt": "Role",
        "filters": [
            [
                "name",
                "in",
                [
                    "ZatGo Company Admin",
                    "ZatGo Branch Admin",
                    "ZatGo Application Admin",
                    "ZatGo Read Only",
                    "VanSale User",
                    "VanSale Admin",
                    "ZatGo Invoice Naming Manager",
                    "ZatGo Accounts & Inventory",
                ],
            ]
        ],
    }
]
