// ZatGo Cash & Bank workspace: balance + movement cards. Custom HTML Block (shadow DOM): `root_element` is the root.
// Data: zatgo_core.api.v1.cash_bank.summary
(function () {
	const root = root_element;
	const select = root.querySelector(".zcb-company");
	const cards = root.querySelector(".zcb-cards");
	const accounts = root.querySelector(".zcb-accounts");
	const esc = (t) => frappe.utils.escape_html(String(t == null ? "" : t));
	const money = (v, c) => frappe.format(v || 0, { fieldtype: "Currency", options: c || undefined }, { only_value: false });

	function card(label, value, cur, cls) {
		return '<div class="zcb-card ' + (cls || "") + '"><span class="zcb-name">' + esc(__(label)) +
			'</span><span class="zcb-val">' + money(value, cur) + "</span></div>";
	}

	function load(company) {
		frappe.call({ method: "zatgo_core.api.v1.cash_bank.summary", args: company ? { company } : {} }).then((r) => {
			const d = (r.message && r.message.data) || r.message || {};
			if (!select.options.length && d.company) {
				frappe.db.get_list("Company", { fields: ["name"], limit: 100 }).then((rows) => {
					select.innerHTML = rows.map((x) => '<option value="' + esc(x.name) + '">' + esc(x.name) + "</option>").join("");
					select.value = d.company;
				});
			}
			const c = d.currency;
			let html = "";
			if (d.accountant) {
				html += card("Cash in Hand", d.cash_in_hand, c) + card("Bank Balance", d.bank_balance, c);
			}
			html += card("Today's Receipts", d.today_receipts, c, "zcb-in") + card("Today's Payments", d.today_payments, c, "zcb-out") +
				card("Monthly Receipts", d.month_receipts, c, "zcb-in") + card("Monthly Payments", d.month_payments, c, "zcb-out") +
				card("Net Cash Movement", d.net_movement, c);
			cards.innerHTML = html;
			accounts.innerHTML = (d.accounts || []).map((a) =>
				'<span class="zcb-acc">' + esc(a.label) + ": <b>" + money(a.balance, c) + "</b></span>").join("");
		});
	}
	select.addEventListener("change", () => load(select.value));
	load();
})();
