// Copyright (c) 2026, ZatGo Innovation and contributors
// License: MIT

// Modules & Features: one row per catalog key, in the app's order. The rows are switched, never added or removed by hand --
// `cannot_add_rows` / `cannot_delete_rows` are grid properties the form has to set itself (they are not DocField properties
// in a DocType JSON). The server still puts back any row that goes missing (zatgo_pos_settings.py::_validate_access).
frappe.ui.form.on("ZatGo POS Settings", {
	refresh(frm) {
		frm.set_df_property("access", "cannot_add_rows", 1);
		frm.set_df_property("access", "cannot_delete_rows", 1);
	},
});
