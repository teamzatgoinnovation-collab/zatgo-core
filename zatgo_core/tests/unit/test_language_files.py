"""Every supported language has a translation file covering the same strings as Arabic, with the same placeholders."""

from __future__ import annotations

import csv
import os
import re
import unittest

from zatgo_core.api.v1.language import SUPPORTED_LANGUAGE_CODES

DIR = os.path.join(os.path.dirname(__file__), "..", "..", "translations")


def _rows(code: str) -> list[tuple[str, str]]:
    with open(os.path.join(DIR, f"{code}.csv"), encoding="utf-8", newline="") as f:
        return [(r[0], r[1]) for r in csv.reader(f)]


class TestLanguageFiles(unittest.TestCase):
    def test_every_supported_language_but_english_has_a_file_with_the_same_strings(self):
        reference = [s for s, _ in _rows("ar")]
        for code in SUPPORTED_LANGUAGE_CODES:
            if code == "en":
                continue
            rows = _rows(code)
            self.assertEqual([s for s, _ in rows], reference, code)
            self.assertTrue(all(t.strip() for _, t in rows), f"{code} has an empty translation")

    def test_placeholders_survive_translation(self):
        for code in SUPPORTED_LANGUAGE_CODES:
            if code == "en":
                continue
            for source, translated in _rows(code):
                self.assertEqual(sorted(re.findall(r"\{\d+\}", source)), sorted(re.findall(r"\{\d+\}", translated)), (code, source))
