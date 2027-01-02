// A settings form is listed in an app's sidebar once per tab (Settings > Payments / Sales & Warehouse ...): all
// those items share one path and differ only by the #tab, which Frappe's sidebar ignores -- it lights the LAST item
// whose path matches. Here the item of the open tab is the lit one: the tab named by the URL hash, the one just
// clicked on the form, else the first.
//
// Opened directly (reload, bookmark) the form may also get another sidebar that lists it (the module's own): the
// settings form of an app always shows that app's sidebar (frappe.boot.zatgo_core.settings_sidebars).
(function () {
	if (!window.frappe || !window.$) return;

	const split = (href) => {
		const [path, tab] = decodeURIComponent(href || "").split("?")[0].split("#");
		return { path: path.replace(/\/$/, ""), tab: tab || "" };
	};

	const highlight = (tab) => {
		try {
			const here = decodeURIComponent(window.location.pathname).replace(/\/$/, "");
			const same = $(".item-anchor")
				.toArray()
				.filter((a) => split($(a).attr("href")).path === here && split($(a).attr("href")).tab);
			if (same.length < 2) return;
			const want = tab || window.location.hash.replace("#", "");
			const pick = same.find((a) => split($(a).attr("href")).tab === want) || same[0];
			same.forEach((a) => $(a).parent().removeClass("active-sidebar"));
			$(pick).parent().addClass("active-sidebar");
			if (frappe.app && frappe.app.sidebar) frappe.app.sidebar.active_item = $(pick).parent();
		} catch (e) {
			/* the highlight is cosmetic */
		}
	};

	const showAppSidebar = () => {
		try {
			const map = (frappe.boot.zatgo_core || {}).settings_sidebars || {};
			const name = frappe.get_route().map((p) => map[decodeURIComponent(p)]).find(Boolean);
			const sb = frappe.app && frappe.app.sidebar;
			if (name && sb && sb.sidebar_title !== name && frappe.boot.workspace_sidebar_item[name.toLowerCase()]) sb.setup(name);
		} catch (e) {
			/* the form works with whichever sidebar Frappe chose */
		}
	};

	// Frappe sets its own highlight on route changes, a moment after them: run after it.
	const later = (tab) =>
		[0, 150, 600].forEach((ms) =>
			setTimeout(() => {
				showAppSidebar();
				highlight(tab);
			}, ms)
		);

	// Capture phase: the form's own tab handler may stop the event before it reaches a delegated listener.
	document.addEventListener(
		"click",
		(e) => {
			const link = e.target.closest && e.target.closest(".form-tabs .nav-link");
			if (link) later(link.getAttribute("data-fieldname"));
		},
		true
	);
	$(window).on("hashchange", () => later());
	$(document).on("page-change form-refresh", () => later());
	if (frappe.router && frappe.router.on) frappe.router.on("change", () => later());
	later();
})();

// Accordion: opening a sidebar section (POS, Items & Pricing, Setup, Reports ...) closes the other sections at the
// same level, so the list stays short. Closing a section, or opening one that is already open, changes nothing else.
// Frappe toggles the section itself; the siblings are closed by clicking their own toggle, a tick later.
(function () {
	if (!window.frappe || !window.$) return;
	let closing = false;
	// A section that was never toggled has no saved state (it starts open), so judge it by its list: hidden = closed.
	const isClosed = (section) => {
		const list = section.querySelector(":scope > .sidebar-child-item");
		return !list || list.classList.contains("hidden");
	};
	document.addEventListener(
		"click",
		(e) => {
			if (closing) return;
			// The whole header row toggles the section (its name as much as the arrow), so listen on the row.
			const row = e.target.closest && e.target.closest(".body-sidebar .section-item > .standard-sidebar-item");
			const section = row && row.closest(".section-item");
			if (!section || !row.querySelector(".drop-icon") || !isClosed(section)) return; // only an opening click
			setTimeout(() => {
				try {
					closing = true;
					Array.from(section.parentElement.children).forEach((other) => {
						if (other === section || !other.classList.contains("section-item") || isClosed(other)) return;
						const toggle = other.querySelector(":scope > .standard-sidebar-item .drop-icon");
						if (toggle) toggle.click();
					});
				} finally {
					closing = false;
				}
			}, 0);
		},
		true
	);
})();

// A report is listed by more than one sidebar (Profit and Loss is in "Financial Reports" and in "ZatGo Reports"), and Frappe
// picks one from where the user came from and a choice its browser remembers -- so the same report looked different on two
// sites or two visits. Rule: a report that "ZatGo Reports" lists always opens under "ZatGo Reports"; a report it does not list
// keeps Frappe's own choice (ERPNext's sidebar). Only the sidebar/breadcrumb changes; the report itself is ERPNext's.
(function () {
	if (!window.frappe || !window.$) return;
	const PREFERRED = "zatgo reports";
	let tries = 0;
	const patch = () => {
		const sb = frappe.app && frappe.app.sidebar;
		if (sb && sb.__zgReports) return true;
		if (!sb || typeof sb.resolve_sidebar !== "function" || typeof sb.get_workspace_sidebars !== "function") return false;
		const original = sb.resolve_sidebar;
		sb.resolve_sidebar = function (entity) {
			try {
				const route = frappe.get_route() || [];
				if (route[0] === "query-report") {
					const candidates = this.get_workspace_sidebars(entity);
					const pick = candidates.find((c) => String(c).toLowerCase() === PREFERRED);
					if (pick) {
						this.preferred_sidebars = candidates;
						return pick;
					}
				}
			} catch (e) {
				console.error(e);
			}
			return original.apply(this, arguments);
		};
		sb.__zgReports = true;
		try {
			if ((frappe.get_route() || [])[0] === "query-report") sb.set_workspace_sidebar();  // the page that is already open
		} catch (e) {
			console.error(e);
		}
		return true;
	};
	const timer = setInterval(() => { if (patch() || ++tries > 75) clearInterval(timer); }, 200);
})();
