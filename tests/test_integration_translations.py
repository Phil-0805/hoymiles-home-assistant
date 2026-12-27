"""Keep shipped translations in sync with the Home Assistant source strings."""

import json
from pathlib import Path
import unittest

INTEGRATION = Path(__file__).resolve().parents[1] / "custom_components/hoymiles_home"


def translation_fields(value, path=()):
    yield path, type(value).__name__
    if isinstance(value, dict):
        for key, child in value.items():
            yield from translation_fields(child, (*path, key))


class TestIntegrationTranslations(unittest.TestCase):
    def test_shipped_translations_match_the_source_fields(self):
        source = json.loads((INTEGRATION / "strings.json").read_text(encoding="utf-8"))
        expected = set(translation_fields(source))
        for language in ("en", "de"):
            with self.subTest(language=language):
                path = INTEGRATION / "translations" / f"{language}.json"
                translation = json.loads(path.read_text(encoding="utf-8"))
                actual = set(translation_fields(translation))
                self.assertSetEqual(expected, actual)
