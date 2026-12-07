#!/usr/bin/env python3
"""Finalize a campaign only after every wave report exists."""

from pathlib import Path
import argparse
import json

from finalize_campaign import finalize_campaign


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-manifest", required=True, type=Path)
    parser.add_argument("--pending-dir", required=True, type=Path)
    parser.add_argument("--status-dir", required=True, type=Path)
    parser.add_argument("--final-pending-output", required=True, type=Path)
    args = parser.parse_args()
    with args.campaign_manifest.open("r", encoding="utf-8") as input_file:
        campaign = json.load(input_file)
    for wave_index in range(int(campaign["wave_count"])):
        tag = f"wave_{wave_index:04d}"
        if not (args.pending_dir / "waves" / f"{tag}.tsv").is_file():
            print(f"Campaign is not ready; pending report missing for {tag}")
            return
        if not (args.status_dir / "waves" / f"{tag}.json").is_file():
            print(f"Campaign is not ready; status report missing for {tag}")
            return
    finalize_campaign(
        args.campaign_manifest,
        args.pending_dir,
        args.status_dir,
        args.final_pending_output,
    )


if __name__ == "__main__":
    main()
