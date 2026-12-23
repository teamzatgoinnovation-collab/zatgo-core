// Help menu > Support Ticket: a small dialog that raises an ERPNext Issue for the signed-in user.
// Always loaded (services/ui_apps.py); works with the SaaS theme on or off. Opened by the Navbar Settings help
// item "Support Ticket" (hooks.py standard_help_items), by the themed user menu (saas_theme.js) and by the "?"
// Help button at the right end of every page header (below).
frappe.provide("zatgo_core.support");

// The visible Help Dropdown items of Navbar Settings (the same list the user menu shows).
zatgo_core.support.help_items = function () {
	return (frappe.boot.navbar_settings?.help_dropdown || []).filter(
		(h) =>
			!h.hidden &&
			h.item_type !== "Separator" &&
			(!h.condition || frappe.utils.eval(h.condition))
	);
};

// A "?" button as the last item of the page header: Help is one click away on every page.
zatgo_core.support.mount_help_button = function () {
	const $content = $(".page-container:visible .page-head .page-head-content").first();
	if (!$content.length || $content.find(".zg-help").length) return;
	const items = zatgo_core.support.help_items();
	if (!items.length) return;

	const $wrap = $(`
		<div class="zg-help" style="position:relative;margin-inline-start:8px;display:flex;align-items:center">
			<button type="button" class="btn btn-default btn-sm icon-btn zg-help-btn"
				aria-haspopup="true" aria-expanded="false" title="${__("Help")}" aria-label="${__("Help")}">
				${frappe.utils.icon("help", "sm")}
			</button>
			<ul class="dropdown-menu dropdown-menu-right zg-help-menu" role="menu"
				style="display:none;position:absolute;top:100%;inset-inline-end:0;margin-top:4px;min-width:220px;z-index:1050"></ul>
		</div>`);
	const $menu = $wrap.find(".zg-help-menu");
	const $btn = $wrap.find(".zg-help-btn");
	items.forEach((h) => {
		const $a = $(`<a class="dropdown-item" role="menuitem" href="#"></a>`).text(__(h.item_label));
		$a.on("click", (e) => {
			e.preventDefault();
			close();
			if (h.item_type === "Route" && h.route) {
				if (/^https?:\/\//.test(h.route)) window.open(h.route, "_blank", "noopener");
				else frappe.set_route(h.route.replace(/^\/(desk|app)\//, ""));
			} else if (h.action) {
				frappe.utils.eval(h.action);
			}
		});
		$menu.append($("<li></li>").append($a));
	});

	function close() {
		$menu.hide();
		$btn.attr("aria-expanded", "false");
	}
	$btn.on("click", (e) => {
		e.stopPropagation();
		const open = $menu.is(":visible");
		close();
		if (!open) {
			$menu.show();
			$btn.attr("aria-expanded", "true");
		}
	});
	$(document).on("click.zg_help", (e) => {
		if (!$(e.target).closest(".zg-help").length) close();
	});
	$wrap.on("keydown", (e) => e.key === "Escape" && close());
	$content.append($wrap);
};

(function () {
	// Page headers are built after each route change (and rebuilt by some views): try a few times.
	const schedule = () => [100, 600, 1500].forEach((ms) => setTimeout(zatgo_core.support.mount_help_button, ms));
	$(document).on("page-change form-refresh", schedule);
	$(schedule);
})();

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
