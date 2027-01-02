// Business-language form for ZatGo Payment. The accounting is done on the server (services/cash_bank.py).
frappe.ui.form.on("ZatGo Payment", {
	setup(frm) {
		frm.set_query("paid_from", () => ({ filters: { company: frm.doc.company, account_type: ["in", ["Cash", "Bank"]], is_group: 0, disabled: 0 } }));
		frm.set_query('category', () => ({ filters: { company: frm.doc.company, transaction_type: 'Payment', enabled: 1 } }));
	},
	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			const def = frappe.defaults.get_user_default("Company");
			if (def) frm.set_value("company", def);
			else frappe.db.get_list("Company", { fields: ["name"], limit: 2 }).then((rows) => {
				if (rows.length === 1) frm.set_value("company", rows[0].name);
			});
		}
	},
	refresh(frm) {
		frm.set_df_property("paid_from", "label", __("Money Paid From"));
		frm.set_df_property("journal_entry", "label", __("Accounting Entry"));
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.page.set_primary_action(__("Confirm Transaction"), () => frm.savesubmit());
		}
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			if (frm.doc.status === "Draft") frm.add_custom_button(__("Send for Approval"), () => frm.call("request_approval").then(() => frm.reload_doc()), __("Approval"));
			if (frm.doc.status === "Pending Approval" || frm.doc.status === "Approved") {
				frm.add_custom_button(__("Approve"), () => frm.call("approve").then(() => frm.reload_doc()), __("Approval"));
				frm.add_custom_button(__("Reject"), () => frm.call("reject").then(() => frm.reload_doc()), __("Approval"));
			}
		}
		if (frm.doc.docstatus === 1 && frm.page.btn_secondary) frm.page.btn_secondary.text(__("Reverse Transaction"));
	},
	company(frm) { frm.set_value('category', null); },
});
