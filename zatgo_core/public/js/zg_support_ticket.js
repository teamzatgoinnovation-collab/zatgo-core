// Help menu > Support Ticket: a small dialog that raises an ERPNext Issue for the signed-in user.
// Always loaded (services/ui_apps.py); works with the SaaS theme on or off. Opened by the Navbar Settings help
// item "Support Ticket" (hooks.py standard_help_items) and by the themed user menu (saas_theme.js).
frappe.provide("zatgo_core.support");

zatgo_core.support.open_ticket_dialog = function () {
	// One id per dialog: a double click or a retry after a slow reply never creates a second ticket.
	const client_id = frappe.utils.get_random(24);
	const dialog = new frappe.ui.Dialog({
		title: __("Support Ticket"),
		fields: [
			{ fieldname: "subject", fieldtype: "Data", label: __("Subject"), reqd: 1, length: 140 },
			{
				fieldname: "priority",
				fieldtype: "Select",
				label: __("Priority"),
				options: ["Low", "Medium", "High"],
				default: "Medium",
			},
			{ fieldname: "description", fieldtype: "Small Text", label: __("What happened?") },
		],
		primary_action_label: __("Send"),
		primary_action(values) {
			dialog.disable_primary_action();
			frappe
				.call({
					method: "zatgo_core.api.v1.support.create_ticket",
					type: "POST",
					args: Object.assign({}, values, { client_id }),
				})
				.then((r) => {
					const ticket = r.message || {};
					dialog.hide();
					frappe.show_alert(
						{
							message: __("Support ticket {0} created", [
								`<a href="${ticket.route}">${frappe.utils.escape_html(ticket.name)}</a>`,
							]),
							indicator: "green",
						},
						8
					);
				})
				.catch(() => dialog.enable_primary_action());
		},
	});
	dialog.show();
};
