from pathlib import Path
import bz2
import json
import tempfile
import unittest

from htrc_ner.language import read_jsonld_language


class LanguageTests(unittest.TestCase):
    def test_reads_nested_language_code(self):
        document = {
            "@graph": [
                {
                    "metadata": {
                        "language": [
                            {"@id": "http://id.loc.gov/vocabulary/languages/eng"}
                        ]
                    }
                }
            ]
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "metadata.json.bz2"
            with bz2.open(path, "wt", encoding="utf-8") as output_file:
                json.dump(document, output_file)
            self.assertEqual(read_jsonld_language(path), "eng")


if __name__ == "__main__":
    unittest.main()

