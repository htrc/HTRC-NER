import unittest

from htrc_ner.recognizer import EntityMention
from htrc_ner.records import build_page_records


class RecordTests(unittest.TestCase):
    def test_preserves_duplicate_mentions_without_textual_order(self):
        mentions = [
            EntityMention("Lincoln", "PERSON"),
            EntityMention("Washington", "GPE"),
            EntityMention("Lincoln", "PERSON"),
            EntityMention("LINCOLN", "PERSON"),
        ]

        records = build_page_records(
            "coo.31924002211419",
            "00000007",
            mentions,
        )
        repeated_records = build_page_records(
            "coo.31924002211419",
            "00000007",
            mentions,
        )

        self.assertEqual(records, repeated_records)
        self.assertEqual(len(records), len(mentions))
        self.assertEqual(
            sorted((record.entity, record.entity_type) for record in records),
            sorted((mention.text, mention.entity_type) for mention in mentions),
        )
        self.assertEqual(
            sum(record.entity == "Lincoln" for record in records),
            2,
        )
        self.assertTrue(all(record.page_seq == "00000007" for record in records))


if __name__ == "__main__":
    unittest.main()
