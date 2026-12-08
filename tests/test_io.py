from pathlib import Path
import tempfile
import unittest
import zipfile

from htrc_ner.exceptions import VolumeReadError
from htrc_ner.io import (
    VolumeReadStats,
    htid_to_flat_output_path,
    htid_to_output_path,
    htid_to_zip_path,
    stream_volume_pages,
)


class IoTests(unittest.TestCase):
    def test_pairtree_zip_path(self):
        root = Path("/pairtree")
        path = htid_to_zip_path("coo.31924002211419", root)
        self.assertEqual(
            path,
            root
            / "coo"
            / "pairtree_root"
            / "31"
            / "92"
            / "40"
            / "02"
            / "21"
            / "14"
            / "19"
            / "31924002211419"
            / "31924002211419.zip",
        )

    def test_output_filename_contains_encoded_htid(self):
        path = htid_to_output_path("ia.ark:/13960/test", Path("/output"))
        self.assertEqual(path.name, "ia.ark+=13960=test.tsv.gz")

    def test_flat_output_path_uses_encoded_htid_filename(self):
        path = htid_to_flat_output_path("ia.ark:/13960/test", Path("/flat"))
        self.assertEqual(path, Path("/flat/ia.ark+=13960=test.tsv.gz"))

    def test_preserves_source_page_sequences_and_missing_page_gaps(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            zip_path = Path(temporary_directory) / "volume.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("00000003.txt", "third")
                archive.writestr("00000001.txt", "first")

            pages = list(stream_volume_pages(zip_path))

            self.assertEqual(
                [page.sequence for page in pages],
                ["00000001", "00000003"],
            )
            self.assertEqual([page.text for page in pages], ["first", "third"])

    def test_rejects_page_filename_without_standard_sequence(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            zip_path = Path(temporary_directory) / "volume.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("page1.txt", "text")

            with self.assertRaises(VolumeReadError):
                list(stream_volume_pages(zip_path))

    def test_skips_duplicate_page_sequences_and_records_failure(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            zip_path = Path(temporary_directory) / "volume.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("first/00000001.txt", "first")
                archive.writestr("second/00000001.txt", "duplicate")

            stats = VolumeReadStats()
            pages = list(stream_volume_pages(zip_path, stats))

            self.assertEqual(len(pages), 1)
            self.assertEqual(pages[0].sequence, "00000001")
            self.assertEqual(stats.failed_pages, 1)

    def test_reads_prefixed_six_digit_source_sequences(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            zip_path = Path(temporary_directory) / "volume.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("volume/volume_000001.txt", "first")
                archive.writestr("volume/volume_000003.txt", "third")

            pages = list(stream_volume_pages(zip_path))

            self.assertEqual(
                [page.sequence for page in pages],
                ["000001", "000003"],
            )

    def test_reads_ucal_prefixed_eight_digit_source_sequences(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            zip_path = Path(temporary_directory) / "volume.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr(
                    "$b166189/UCAL\\_$B166189_00000239.txt",
                    "later",
                )
                archive.writestr(
                    "$b166189/UCAL\\_$B166189_00000003.txt",
                    "earlier",
                )

            pages = list(stream_volume_pages(zip_path))

            self.assertEqual(
                [page.sequence for page in pages],
                ["00000003", "00000239"],
            )

    def test_ignores_known_non_page_text_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            zip_path = Path(temporary_directory) / "volume.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("volume/00000001.txt", "page")
                archive.writestr("volume/notes.txt", "notes")
                archive.writestr("volume/pagedata.txt", "metadata")

            pages = list(stream_volume_pages(zip_path))

            self.assertEqual([page.sequence for page in pages], ["00000001"])


if __name__ == "__main__":
    unittest.main()
