from pathlib import Path
import csv
from collections import Counter
import tempfile
import unittest
import zipfile

from htrc_ner.pipeline import MultilingualNerPipeline
from htrc_ner.recognizer import EntityMention


class FakeLanguageResolver:
    def resolve(self, htid, sample_pages, metadata_root):
        return "spa"


class FakeRecognizer:
    def extract(self, text):
        if "Lincoln" not in text:
            return []
        return [
            EntityMention("Abraham Lincoln", "PERSON"),
            EntityMention("Abraham Lincoln", "PERSON"),
            EntityMention("Washington", "GPE"),
        ]


class FakeModel:
    backend = "stanza"
    corpus = "test"
    package = "test"


class FakeRecognizerPool:
    def __init__(self, recognizer):
        self.recognizer = recognizer

    def model_for_language(self, language):
        return FakeModel()

    def recognizer_for_language(self, language):
        return self.recognizer


class PipelineTests(unittest.TestCase):
    def test_processes_pages_and_exports_each_mention(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            zip_path = root / "volume.zip"
            output_path = root / "entities.tsv"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("00000001.txt", "Abraham Lincoln visited Washington.")
                archive.writestr("00000002.txt", "Digitized by Google")

            pipeline = MultilingualNerPipeline(
                recognizer_pool=FakeRecognizerPool(FakeRecognizer()),
                language_resolver=FakeLanguageResolver(),
            )
            result = pipeline.process_volume(
                "coo.31924002211419",
                zip_path,
                output_path,
                metadata_root=None,
            )

            self.assertEqual(result.total_pages, 2)
            self.assertEqual(result.processed_pages, 1)
            self.assertEqual(result.boilerplate_pages, 1)
            self.assertEqual(result.entity_mentions, 3)
            with output_path.open("r", encoding="utf-8", newline="") as input_file:
                rows = list(csv.DictReader(input_file, delimiter="\t"))
            self.assertEqual(len(rows), 3)
            self.assertEqual(
                Counter((row["entity"], row["type"]) for row in rows),
                Counter(
                    {
                        ("Abraham Lincoln", "PERSON"): 2,
                        ("Washington", "GPE"): 1,
                    }
                ),
            )
            self.assertTrue(all(row["page_seq"] == "00000001" for row in rows))
            self.assertNotIn("count", rows[0])


if __name__ == "__main__":
    unittest.main()
