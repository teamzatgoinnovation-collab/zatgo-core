// Users & Access: give people a ready role, choose their screens, limit them to a company / warehouse / item group /
// customer. Every rule is on the server (zatgo_core.api.v1.access, services/access_admin.py); this page only shows it.
frappe.pages["zg-users-access"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Users & Access"), single_column: true });
	const root = document.createElement("div");
	root.className = "zg-ua";
	page.main[0].appendChild(root);

	const API = "zatgo_core.api.v1.access.";
	const LIMITS = { companies: __("Companies"), warehouses: __("Warehouses"), item_groups: __("Item groups"), customers: __("Customers") };
	let setup = null;

	// DOM builder: text goes in as text nodes, never as HTML.
	const h = (tag, props, ...kids) => {
		const el = document.createElement(tag);
		for (const [k, v] of Object.entries(props || {})) {
			if (v === false || v == null) continue;
			if (k === "class") el.className = v;
			else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
			else if (k === "value") el.value = v;
			else el.setAttribute(k, v === true ? "" : v);
		}
		kids.flat().forEach((c) => c != null && c !== false && el.append(c));
		return el;
	};
	// frappe.call is a jQuery promise: wrap it. A server error is shown by Frappe itself.
	const call = (method, args, type) =>
		Promise.resolve(frappe.call({ method: API + method, args: args || {}, type: type || "GET" })).then((r) => {
			const m = r && r.message;
			if (m && m.success === false) throw new Error((m.error && m.error.message) || __("Request failed"));
			return m && m.data !== undefined ? m.data : m;
		});
	const post = (method, args) => call(method, args, "POST");
	const fail = (e) => e instanceof Error && frappe.msgprint(e.message);
	const css = (s) => { const st = document.createElement("style"); st.textContent = s; document.head.append(st); };
	css(`.zg-ua .zg-ua-bar{display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap}
	.zg-ua table{width:100%;border-collapse:collapse}.zg-ua th,.zg-ua td{padding:8px 10px;border-bottom:1px solid var(--border-color);text-align:start;vertical-align:top}
	.zg-ua .zg-ua-card{border:1px solid var(--border-color);border-radius:8px;padding:14px;margin-bottom:12px;background:var(--card-bg)}
	.zg-ua .zg-ua-personas{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px}
	.zg-ua .zg-ua-persona{border:1px solid var(--border-color);border-radius:8px;padding:10px;cursor:pointer;text-align:start;background:var(--card-bg)}
	.zg-ua .zg-ua-persona.on{border-color:var(--primary);box-shadow:0 0 0 1px var(--primary)}
	.zg-ua .zg-ua-muted{color:var(--text-muted);font-size:12px}.zg-ua .zg-ua-off{opacity:.55}
	.zg-ua .zg-ua-chk{display:flex;gap:6px;align-items:center;margin:4px 0}.zg-ua .zg-ua-chip{display:inline-block;background:var(--control-bg);border-radius:12px;padding:2px 10px;margin:2px;font-size:12px}`);

	const mount = (...kids) => { root.replaceChildren(...kids.flat().filter(Boolean)); };
	const chips = (items) => (items || []).map((t) => h("span", { class: "zg-ua-chip" }, t));

	// ---------------- people list ----------------
	const showList = (search) => {
		call("people", { search: search || "" }).then((rows) => {
			const box = h("input", { class: "form-control", style: "max-width:260px", placeholder: __("Search people"), value: search || "" });
			box.addEventListener("keydown", (e) => e.key === "Enter" && showList(box.value));
			const body = rows.map((r) =>
				h("tr", { class: r.enabled ? "" : "zg-ua-off" },
					h("td", {}, h("b", {}, r.name || r.email), h("div", { class: "zg-ua-muted" }, r.email)),
					h("td", {}, r.label, r.is_access_manager ? h("div", { class: "zg-ua-muted" }, __("Can manage access")) : null),
					h("td", {}, chips(Object.entries(r.limits || {}).flatMap(([k, v]) => v.map((x) => `${LIMITS[k] || k}: ${x}`)))),
					h("td", {}, r.enabled ? __("Active") : __("Disabled"), h("div", { class: "zg-ua-muted" }, r.last_login ? frappe.datetime.str_to_user(r.last_login) : __("Never signed in"))),
					h("td", {},
						r.manageable
							? h("button", { class: "btn btn-xs btn-default", onclick: () => showEditor(r.email) }, __("Edit"))
							: h("span", { class: "zg-ua-muted" }, r.note || ""))));
			mount(
				h("div", { class: "zg-ua-bar" }, box,
					h("button", { class: "btn btn-sm btn-default", onclick: () => showList(box.value) }, __("Search")),
					h("button", { class: "btn btn-sm btn-primary", onclick: () => showEditor(null) }, __("Add person"))),
				h("div", { class: "zg-ua-card" },
					rows.length
						? h("table", {}, h("thead", {}, h("tr", {}, ["Person", "Access", "Limited to", "Status", ""].map((t) => h("th", {}, __(t))))), h("tbody", {}, body))
						: h("div", { class: "zg-ua-muted" }, __("No people found."))));
		}).catch(fail);
	};

	// ---------------- add / edit one person ----------------
	const showEditor = (email) => {
		const load = email ? call("person", { email }) : Promise.resolve({ email: "", name: "", roles: [], persona: null, limits: {}, enabled: 1, custom: false });
		load.then((p) => {
			const st = { persona: p.persona, roles: new Set(p.roles), limits: JSON.parse(JSON.stringify(p.limits || {})) };
			const personaBox = h("div", { class: "zg-ua-personas" });
			const screensBox = h("div", {});
			const previewBox = h("div", { class: "zg-ua-muted" });
			const limitsBox = h("div", {});
			const emailIn = h("input", { class: "form-control", type: "email", value: p.email, disabled: email ? true : false, placeholder: "name@company.com" });
			const nameIn = h("input", { class: "form-control", value: p.name || "", disabled: email ? true : false, placeholder: __("First name") });

			const drawPreview = () => {
				const roles = [...st.roles];
				if (!roles.length) { previewBox.replaceChildren(__("Choose a role or at least one screen.")); return; }
				call("preview", { roles: JSON.stringify(roles) }).then((secs) =>
					previewBox.replaceChildren(h("b", {}, __("This person will see in ZatGo ERP:")),
						...secs.map((s) => h("div", {}, h("span", { class: "zg-ua-muted" }, s.section + ": "), s.links.join(", "))))).catch(fail);
			};
			const drawPersonas = () => personaBox.replaceChildren(...setup.personas.map((x) =>
				h("button", { type: "button", class: "zg-ua-persona" + (st.persona === x.name ? " on" : ""), disabled: !x.ready,
					onclick: () => { st.persona = x.name; st.roles = new Set(x.roles); drawPersonas(); drawScreens(); drawPreview(); } },
					h("b", {}, x.label), h("div", { class: "zg-ua-muted" }, x.description))));
			const drawScreens = () => screensBox.replaceChildren(...setup.screens.map((s) => {
				const cb = h("input", { type: "checkbox" });
				cb.checked = st.roles.has(s.role);
				cb.addEventListener("change", () => { cb.checked ? st.roles.add(s.role) : st.roles.delete(s.role); st.persona = null; drawPersonas(); drawPreview(); });
				return h("label", { class: "zg-ua-chk" }, cb, s.label);
			}));
			const drawLimits = () => limitsBox.replaceChildren(...Object.entries(LIMITS).map(([kind, label]) => {
				const cur = st.limits[kind] || (st.limits[kind] = []);
				const list = h("div", {});
				const paint = () => list.replaceChildren(...cur.map((v) => h("span", { class: "zg-ua-chip" }, v + " ",
					h("a", { href: "#", onclick: (e) => { e.preventDefault(); cur.splice(cur.indexOf(v), 1); paint(); } }, "\u00d7"))));
				const dl = h("datalist", { id: "zg-ua-" + kind });
				const inp = h("input", { class: "form-control", list: "zg-ua-" + kind, placeholder: __("Add {0}", [label.toLowerCase()]) });
				inp.addEventListener("input", () => call("choices", { kind, txt: inp.value }).then((c) => dl.replaceChildren(...c.map((x) => h("option", { value: x.value })))).catch(() => {}));
				inp.addEventListener("change", () => { if (inp.value && !cur.includes(inp.value)) { cur.push(inp.value); paint(); } inp.value = ""; });
				paint();
				return h("div", { class: "form-group" }, h("label", { class: "control-label" }, label), inp, dl, list);
			}));

			const save = () => {
				const roles = [...st.roles];
				const access = { persona: st.persona || "", roles: JSON.stringify(roles) };
				const limits = JSON.stringify(st.limits);
				let work;
				if (email) {
					work = post("set_access", { email, ...access }).then(() => post("set_limits", { email, limits }));
				} else {
					work = post("create_person", { email: emailIn.value, first_name: nameIn.value, ...access })
						.then((np) => post("set_limits", { email: np.email, limits }));
				}
				work.then(() => { frappe.show_alert({ message: __("Saved"), indicator: "green" }); showList(); }).catch(fail);
			};
			const toggle = () => post("set_enabled", { email, enabled: p.enabled ? 0 : 1 }).then(() => showList()).catch(fail);

			drawPersonas(); drawScreens(); drawLimits(); if (st.roles.size) drawPreview();
			mount(
				h("div", { class: "zg-ua-bar" }, h("button", { class: "btn btn-sm btn-default", onclick: () => showList() }, "\u2190 " + __("Back"))),
				h("div", { class: "zg-ua-card" }, h("h5", {}, email ? p.name || email : __("New person")),
					email ? h("div", { class: "zg-ua-muted" }, p.email) : h("div", {}, emailIn, h("div", { style: "height:8px" }), nameIn)),
				h("div", { class: "zg-ua-card" }, h("h5", {}, __("1. Role")), personaBox,
					p.custom && email ? h("div", { class: "zg-ua-muted", style: "margin-top:8px" }, __("This person has a custom set of screens.")) : null),
				h("div", { class: "zg-ua-card" }, h("h5", {}, __("2. Screens")), screensBox, previewBox),
				h("div", { class: "zg-ua-card" }, h("h5", {}, __("3. Limit to (optional)")),
					h("div", { class: "zg-ua-muted" }, __("Leave empty to allow all. A limit hides every other record of that kind from this person.")), limitsBox),
				h("div", { class: "zg-ua-bar" },
					h("button", { class: "btn btn-primary", onclick: save }, email ? __("Save") : __("Create person")),
					email ? h("button", { class: "btn btn-default", onclick: toggle }, p.enabled ? __("Disable") : __("Enable")) : null,
					(email && setup.is_system_manager) ? h("button", { class: "btn btn-default", onclick: () =>
						post("set_access_manager", { email, on: p.is_access_manager ? 0 : 1 }).then(() => showList()).catch(fail) },
						p.is_access_manager ? __("Remove manager rights") : __("Let this person manage access")) : null));
		}).catch(fail);
	};

	call("setup").then((s) => { setup = s; showList(); }).catch(fail);
};
