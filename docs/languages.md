# Languages

The Language Switcher (switched on per site in ZatGo System Settings) lets each user pick their own language; it writes the
native `User.language`. Supported codes: `api/v1/language.py::SUPPORTED_LANGUAGE_CODES` = English, Arabic (`ar`), Urdu (`ur`),
Hindi (`hi`), French (`fr`) and Bengali (`bn`). `ensure_ui_apps()` enables their Language records on install and every migrate.

- ZatGo's own strings live in `zatgo_core/translations/<code>.csv` (source text, translation). Frappe and ERPNext ship their own
  translations for their screens, so a language is only as complete as those plus these files.
- All five files carry the same 40 strings (language switcher, ZatGo Apps screens, duplicate-prevention prompts, Help menu and
  Support Ticket). `tests/unit/test_language_files.py` keeps them in step and checks `{0}` placeholders survive.
- **Machine-drafted:** the `ur`, `hi`, `fr` and `bn` files were written without a native-speaker review. Have one read them before
  customers see them; correct the CSV in place.
- **Urdu layout:** Frappe treats only `ar`, `he`, `fa`, `ps` as right-to-left, so with Urdu selected the text is Urdu but the page
  layout stays left-to-right. Fixing that means overriding Frappe's `is_rtl` (Python and JS) and loading its RTL stylesheet; not done.
- Adding a language: add the code to `SUPPORTED_LANGUAGE_CODES`, add `<code>.csv` with the same strings as `ar.csv`, run the tests.

## Where the switcher sits

The language selector is in the page header, right before the "?" Help button, and follows the header from page to page
(`public/language_switcher/js/language_switcher.js`, `_remount`). On phones only the globe shows. Pages with no page header
(login, setup wizard) keep the old fixed top-centre fallback.
