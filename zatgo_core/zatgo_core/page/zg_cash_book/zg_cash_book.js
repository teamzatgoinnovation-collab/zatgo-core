frappe.pages["zg-cash-book"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Cash Book"), single_column: true });
	const KIND = "Cash";
	const company = page.add_field({ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company",
		default: frappe.defaults.get_user_default("Company"), change: load });
	const account = page.add_field({ fieldname: "account", label: __("Account"), fieldtype: "Link", options: "Account",
		get_query: () => ({ filters: { account_type: KIND, is_group: 0, company: company.get_value() } }), change: load });
	const from = page.add_field({ fieldname: "from_date", label: __("From"), fieldtype: "Date", default: frappe.datetime.month_start(), change: load });
	const to = page.add_field({ fieldname: "to_date", label: __("To"), fieldtype: "Date", default: frappe.datetime.get_today(), change: load });
	const body = $('<div class="zg-book"></div>').appendTo(page.main);
	const esc = frappe.utils.escape_html;
	const money = (v) => format_currency(v || 0);
	function load() {
		frappe.call({ method: "zatgo_core.api.v1.cash_bank.book", args: { kind: KIND, company: company.get_value(), account: account.get_value(),
			from_date: from.get_value(), to_date: to.get_value() } }).then((r) => {
			const d = (r.message && r.message.data) || {};
			const rows = (d.lines || []).map((l) => "<tr><td>" + esc(frappe.datetime.str_to_user(l.posting_date)) + "</td><td>" + esc(l.account) +
				'</td><td><a href="/desk/' + frappe.router.slug(l.voucher_type) + "/" + encodeURIComponent(l.voucher_no) + '">' + esc(l.voucher_no) +
				'</a></td><td class="text-right">' + money(l.debit) + '</td><td class="text-right">' + money(l.credit) +
				'</td><td class="text-right">' + money(l.balance) + "</td></tr>").join("");
			body.html('<table class="table table-bordered"><thead><tr><th>' + __("Date") + "</th><th>" + __("Account") + "</th><th>" + __("Voucher") +
				'</th><th class="text-right">' + __("Money In") + '</th><th class="text-right">' + __("Money Out") + '</th><th class="text-right">' + __("Balance") +
				"</th></tr></thead><tbody><tr><td colspan=5><b>" + __("Opening Balance") + '</b></td><td class="text-right"><b>' + money(d.opening) + "</b></td></tr>" +
				rows + "<tr><td colspan=5><b>" + __("Closing Balance") + '</b></td><td class="text-right"><b>' + money(d.closing) + "</b></td></tr></tbody></table>");
		});
	}
	load();
};
