from pathlib import Path
import csv
import gzip
import tempfile
import unittest

from htrc_ner.export import (
    is_complete_entity_tsv,
    mirror_entity_tsv,
    write_entity_tsv,
    write_json_once,
)
from htrc_ner.records import EntityRecord


class ExportTests(unittest.TestCase):
    def test_atomic_entity_export_has_expected_schema(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "entities.tsv"
            records = [
                EntityRecord("00000001", "Abraham Lincoln", "PERSON"),
                EntityRecord("00000001", "Washington", "GPE"),
            ]

            write_entity_tsv(output_path, records)

            self.assertTrue(is_complete_entity_tsv(output_path))
            with output_path.open("r", encoding="utf-8", newline="") as input_file:
                rows = list(csv.reader(input_file, delimiter="\t"))
            self.assertEqual(rows[0], ["page_seq", "entity", "type"])
            self.assertEqual(rows[1], ["00000001", "Abraham Lincoln", "PERSON"])
            self.assertEqual(list(output_path.parent.glob("*.tmp")), [])

    def test_truncated_entity_export_is_not_complete(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "entities.tsv"
            output_path.write_bytes(
                b"page_seq\tentity\ttype\n00000001\tLincoln\t"
            )
            self.assertFalse(is_complete_entity_tsv(output_path))

    def test_truncated_gzip_checkpoint_is_not_complete(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "entities.tsv.gz"
            write_entity_tsv(
                output_path,
                [EntityRecord("00000001", "Lincoln", "PERSON")],
            )
            output_path.write_bytes(output_path.read_bytes()[:-8])

            self.assertFalse(is_complete_entity_tsv(output_path))

    def test_malformed_gzip_row_is_not_complete(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "entities.tsv.gz"
            with gzip.open(output_path, "wt", encoding="utf-8", newline="") as file:
                file.write("page_seq\tentity\ttype\n")
                file.write("00000001\tLincoln\n")

            self.assertFalse(is_complete_entity_tsv(output_path))

    def test_old_aggregated_schema_is_not_a_complete_checkpoint(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "entities.tsv"
            output_path.write_text(
                "page_seq\tentity_text\tentity_type\tcount\n"
                "1\tLincoln\tPERSON\t2\n",
                encoding="utf-8",
            )

            self.assertFalse(is_complete_entity_tsv(output_path))

    def test_flat_mirror_matches_canonical_entity_output(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source_path = root / "pairtree" / "entities.tsv"
            destination_path = root / "flat" / "volume.tsv"
            write_entity_tsv(
                source_path,
                [EntityRecord("00000001", "Abraham Lincoln", "PERSON")],
            )
            write_entity_tsv(
                destination_path,
                [EntityRecord("00000001", "Stale Entity", "PERSON")],
            )

            mirror_entity_tsv(source_path, destination_path)

            self.assertTrue(is_complete_entity_tsv(destination_path))
            self.assertEqual(source_path.read_bytes(), destination_path.read_bytes())
            self.assertEqual(list(destination_path.parent.glob("*.tmp")), [])

    def test_json_validation_can_ignore_run_timestamp(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "provenance.json"
            write_json_once(
                output_path,
                {"run_id": "slurm_1", "created_at_utc": "first"},
                ignored_fields=frozenset({"created_at_utc"}),
            )
            write_json_once(
                output_path,
                {"run_id": "slurm_1", "created_at_utc": "second"},
                ignored_fields=frozenset({"created_at_utc"}),
            )

            self.assertIn("first", output_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
