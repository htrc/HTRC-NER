from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import csv
import json
import os
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.dispatch_campaign import next_wave
from scripts.publish_wave_reports import publish_wave_reports
from scripts.validate_production_inputs import validate_production_inputs
from scripts.validate_wave_reports import validate_wave_reports
from htrc_ner.cli import is_terminal_pending_error
from htrc_ner.exceptions import (
    CorruptZipError,
    OutputValidationError,
    StanzaModelError,
    UnsupportedLanguageError,
    ZipNotFoundError,
    ZipPermissionError,
    ZipReadError,
)


class ProductionSafetyTests(unittest.TestCase):
    def test_only_source_failures_are_terminal_pending(self):
        missing = ZipNotFoundError(Path("missing.zip"), "missing")
        corrupt = CorruptZipError(Path("bad.zip"), "corrupt")

        self.assertTrue(is_terminal_pending_error(missing))
        self.assertTrue(is_terminal_pending_error(corrupt))
        self.assertTrue(is_terminal_pending_error(UnsupportedLanguageError("eng")))
        self.assertFalse(is_terminal_pending_error(ZipPermissionError(Path("x"), "denied")))
        self.assertFalse(is_terminal_pending_error(ZipReadError(Path("x"), "read failed")))
        self.assertFalse(is_terminal_pending_error(StanzaModelError("model failed")))
        self.assertFalse(is_terminal_pending_error(OutputValidationError("write failed")))

    def test_exhausted_wave_waits_for_other_active_waves(self):
        waves = [{"wave_index": 0}, {"wave_index": 1}]
        submissions = {
            0: [
                {"array_job_id": "10", "finalizer_job_id": "20"},
                {"array_job_id": "11", "finalizer_job_id": "21"},
            ],
            1: [{"array_job_id": "12", "finalizer_job_id": "22"}],
        }
        with patch(
            "scripts.dispatch_campaign.finalizer_state",
            return_value="COMPLETED",
        ), patch("scripts.dispatch_campaign.time.monotonic", return_value=1000.0):
            candidate = next_wave(
                waves,
                submissions,
                set(),
                {"12_0"},
                {0: 0.0},
                2,
            )
            self.assertIsNone(candidate)
            with self.assertRaises(RuntimeError):
                next_wave(
                    waves,
                    submissions,
                    {1},
                    set(),
                    {0: 0.0},
                    2,
                )

    def test_missing_shard_fails_input_preflight(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            missing_shard = root / "spa_000000.tsv"
            manifest = root / "shards_manifest.txt"
            counts = root / "shard_counts.tsv"
            manifest.write_text(f"{missing_shard}\n", encoding="utf-8")
            with counts.open("w", encoding="utf-8", newline="") as output_file:
                writer = csv.writer(output_file, delimiter="\t", lineterminator="\n")
                writer.writerow(("path", "language", "record_count"))
                writer.writerow((missing_shard, "spa", 1))

            with self.assertRaisesRegex(RuntimeError, "does not exist"):
                validate_production_inputs(manifest, counts, 1, 1, root)

    def test_wave_reconciliation_matches_pending_and_status(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            campaign = root / "campaign.json"
            pending = root / "pending.tsv"
            status = root / "status.json"
            campaign.write_text(
                json.dumps(
                    {
                        "wave_count": 1,
                        "waves": [
                            {"wave_index": 0, "task_count": 1, "record_count": 2}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            pending.write_text(
                "htid\treason_code\tdetail\nmdp.1\tZIP_NOT_FOUND\tmissing\n",
                encoding="utf-8",
            )
            status.write_text(
                json.dumps(
                    {
                        "task_count": 1,
                        "input_records": 2,
                        "attempted": 2,
                        "successful": 1,
                        "processed_new": 1,
                        "checkpointed": 0,
                        "pending": 1,
                    }
                ),
                encoding="utf-8",
            )

            validate_wave_reports(campaign, 0, pending, status)
            payload = json.loads(status.read_text(encoding="utf-8"))
            payload["pending"] = 2
            payload["successful"] = 0
            payload["processed_new"] = 0
            status.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "pending records"):
                validate_wave_reports(campaign, 0, pending, status)

    def test_wave_reports_are_published_only_as_a_valid_pair(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            staged_pending = root / "attempts" / "pending.tsv"
            staged_status = root / "attempts" / "status.json"
            pending_output = root / "pending" / "wave_0000.tsv"
            status_output = root / "status" / "wave_0000.json"
            staged_pending.parent.mkdir()
            staged_pending.write_text("new pending\n", encoding="utf-8")
            staged_status.write_text('{"complete": true}\n', encoding="utf-8")
            pending_output.parent.mkdir()
            status_output.parent.mkdir()
            pending_output.write_text("old pending\n", encoding="utf-8")
            status_output.write_text('{"complete": false}\n', encoding="utf-8")

            publish_wave_reports(
                staged_pending,
                staged_status,
                pending_output,
                status_output,
            )

            self.assertEqual(
                pending_output.read_text(encoding="utf-8"),
                "new pending\n",
            )
            self.assertEqual(
                status_output.read_text(encoding="utf-8"),
                '{"complete": true}\n',
            )
            self.assertFalse(staged_pending.exists())
            self.assertFalse(staged_status.exists())

    def test_partial_wave_publication_does_not_leave_a_report_pair(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            staged_pending = root / "attempts" / "pending.tsv"
            staged_status = root / "attempts" / "status.json"
            pending_output = root / "pending" / "wave_0000.tsv"
            status_output = root / "status" / "wave_0000.json"
            staged_pending.parent.mkdir()
            staged_pending.write_text("pending\n", encoding="utf-8")
            staged_status.write_text("{}\n", encoding="utf-8")
            real_replace = os.replace

            def fail_status_publication(source, destination):
                if Path(source) == staged_status:
                    raise OSError("simulated status publication failure")
                real_replace(source, destination)

            with patch(
                "scripts.publish_wave_reports.os.replace",
                side_effect=fail_status_publication,
            ):
                with self.assertRaisesRegex(OSError, "simulated"):
                    publish_wave_reports(
                        staged_pending,
                        staged_status,
                        pending_output,
                        status_output,
                    )

            self.assertFalse(pending_output.exists())
            self.assertFalse(status_output.exists())


if __name__ == "__main__":
    unittest.main()
