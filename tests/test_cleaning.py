import unittest

from htrc_ner.cleaning import clean_page_text
from htrc_ner.config import HEADER_KEYWORDS_BY_LANGUAGE


class CleaningTests(unittest.TestCase):
    def test_removes_margin_lines_and_merges_line_break_hyphenation(self):
        page = "\n".join(
            [
                "CAPITULO IV",
                "President Abra-",
                "ham Lincoln spoke.",
                "This is a body line.",
                "This is another body line.",
                "The page keeps punctuation, 1865, and Case.",
                "Another body line.",
                "One final body line.",
                "42",
            ]
        )

        cleaned = clean_page_text(
            page,
            header_keywords=HEADER_KEYWORDS_BY_LANGUAGE["spa"],
        )

        self.assertIsNotNone(cleaned)
        self.assertNotIn("CAPITULO IV", cleaned)
        self.assertNotIn("\n42", cleaned)
        self.assertIn("Abraham Lincoln", cleaned)
        self.assertIn("punctuation, 1865, and Case.", cleaned)

    def test_removes_scanner_boilerplate_page(self):
        self.assertIsNone(clean_page_text("Digitized by Google\nLibrary copy"))

    def test_preserves_inline_hyphen(self):
        cleaned = clean_page_text("This page contains a well-known person.")
        self.assertEqual(cleaned, "This page contains a well-known person.")


if __name__ == "__main__":
    unittest.main()
