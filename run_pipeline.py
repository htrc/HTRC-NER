#!/usr/bin/env python3
"""Run the HTRC NER command-line application from a source checkout."""

from pathlib import Path
import sys


SOURCE_ROOT = Path(__file__).resolve().parent / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from htrc_ner.cli import main


if __name__ == "__main__":
    main()

