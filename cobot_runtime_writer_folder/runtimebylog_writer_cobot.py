"""Recover complete screw cycles from overlapping Log-EN snapshots."""
from __future__ import annotations

import argparse
from pathlib import Path

from .cobot_runtime_writer.config import LOG_FOLDER
from .cobot_runtime_writer.storage import get_engine
from .cobot_runtime_writer.sync import (
    run_once as run_once,
)
from .cobot_runtime_writer.parser import build_board_dataframe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-folder", type=Path, default=LOG_FOLDER)
    parser.add_argument("--dry-run", action="store_true", help="Parse logs without connecting to MySQL")
    parser.add_argument("--verbose", action="store_true", help="Print every log path as it is processed")
    parser.add_argument("--full-scan", action="store_true", help="Reparse all logs and rebuild runtime intervals")
    args = parser.parse_args()
    if args.dry_run:
        build_board_dataframe(args.log_folder, verbose=args.verbose)
    else:
        run_once(get_engine(), args.log_folder, force=args.full_scan, verbose=args.verbose)


if __name__ == "__main__":
    main()
