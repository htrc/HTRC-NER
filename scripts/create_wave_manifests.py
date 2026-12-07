#!/usr/bin/env python3
"""Split a shard manifest into bounded production submission waves."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import json
import os
import shutil


def normalize_path(value: str | Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(str(value))))


def load_shard_counts(path: Path) -> dict[Path, int]:
    counts: dict[Path, int] = {}
    with path.open("r", encoding="utf-8", newline="") as input_file:
        reader = csv.DictReader(input_file, delimiter="\t")
        if not {"path", "record_count"}.issubset(reader.fieldnames or ()):
            raise RuntimeError(f"Invalid shard-count header in {path}")
        for row in reader:
            shard_path = normalize_path(row["path"])
            record_count = int(row["record_count"])
            if shard_path in counts or record_count <= 0:
                raise RuntimeError(f"Invalid shard count for {shard_path}")
            counts[shard_path] = record_count
    return counts


def create_wave_manifests(
    shard_manifest: Path,
    shard_counts_path: Path,
    output_dir: Path,
    wave_size: int,
    overwrite: bool,
) -> Path:
    shard_paths = [
        normalize_path(line.strip())
        for line in shard_manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not shard_paths or len(set(shard_paths)) != len(shard_paths):
        raise RuntimeError(f"Shard manifest is empty or contains duplicates: {shard_manifest}")
    counts = load_shard_counts(shard_counts_path)
    if set(shard_paths) != set(counts):
        raise RuntimeError("Shard manifest and shard-count paths do not match")

    if output_dir.exists():
        if not overwrite:
            raise RuntimeError(f"Wave directory already exists: {output_dir}")
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)

    waves = []
    for wave_index, start in enumerate(range(0, len(shard_paths), wave_size)):
        paths = shard_paths[start : start + wave_size]
        wave_path = output_dir / f"wave_{wave_index:04d}.manifest"
        wave_path.write_text(
            "".join(f"{path}\n" for path in paths),
            encoding="utf-8",
        )
        waves.append(
            {
                "wave_index": wave_index,
                "manifest": str(normalize_path(wave_path)),
                "task_count": len(paths),
                "record_count": sum(counts[path] for path in paths),
            }
        )

    campaign = {
        "schema_version": "1.0",
        "source_shard_manifest": str(normalize_path(shard_manifest)),
        "source_shard_counts": str(normalize_path(shard_counts_path)),
        "wave_size": wave_size,
        "total_shards": len(shard_paths),
        "total_records": sum(counts.values()),
        "wave_count": len(waves),
        "waves": waves,
    }
    campaign_path = output_dir / "campaign_manifest.json"
    campaign_path.write_text(
        json.dumps(campaign, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Campaign records: {campaign['total_records']:,}")
    print(f"Task shards: {campaign['total_shards']:,}")
    print(f"Submission waves: {campaign['wave_count']:,}")
    return campaign_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shard-manifest", required=True, type=Path)
    parser.add_argument("--shard-counts", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--wave-size", required=True, type=int)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.wave_size <= 999:
        parser.error("--wave-size must be between 1 and 999")
    create_wave_manifests(
        args.shard_manifest,
        args.shard_counts,
        args.output_dir,
        args.wave_size,
        args.overwrite,
    )


if __name__ == "__main__":
    main()
