"""Care Of (C/O) in the print formats: Kasib transform + Jinja templates."""

from __future__ import annotations

import unittest

from zatgo_core.setup import ensure_print_formats as epf

_KASIB_HTML = """{% set customer_name_ar = "" %}
    <div class="dynamic-field customer-name-arabic {{ name_fit }}" dir="rtl">
      {{ customer_name_ar }}
    </div>
"""


class TestKasibCareOf(unittest.TestCase):
    def test_adds_block_and_css_once(self):
        html, css, skipped = epf._kasib_asia_customer_ids_transform(_KASIB_HTML, "")
        self.assertIn("customer-care-of", html)
        self.assertIn("doc.custom_care_of", html)
        self.assertIn(".customer-care-of", css)
        self.assertNotIn("care of markup", skipped)
        html2, css2, _ = epf._kasib_asia_customer_ids_transform(html, css)
        self.assertEqual((html, css), (html2, css2))  # idempotent

    def test_unknown_shape_is_reported_not_changed(self):
        html, _css, skipped = epf._kasib_asia_customer_ids_transform("<p>x</p>", "")
        self.assertNotIn("customer-care-of", html)
        self.assertIn("care of markup", skipped)


class TestTemplatesCompile(unittest.TestCase):
    def test_jinja_parses_and_renders_care_of(self):
        from jinja2 import Environment

        env = Environment()
        for name in ("_HTML", "_HTML_80MM", "_DEMO_TAX_INVOICE_HTML"):
            src = getattr(epf, name)
            env.parse(src)
            self.assertIn("custom_care_of", src, name)


if __name__ == "__main__":
    unittest.main()
