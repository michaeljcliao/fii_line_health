"""Entry point and compatibility imports for the cobot log writer."""

from pathlib import Path

from .cobot_runtime_writer.config import LOG_FOLDER
from .cobot_runtime_writer.log_files import list_hourly_log_files
from .cobot_runtime_writer.storage import get_engine
from .cobot_runtime_writer.sync import (
    sync_vision_events,
    run_once as run_once,
)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="HS runtime and vision log writer")
    parser.add_argument("--backfill-boardresult", action="store_true",
                        help="Rescan all available logs for vision events only")
    args = parser.parse_args()
    if args.backfill_boardresult:
        root = Path(LOG_FOLDER)
        files = list_hourly_log_files(root)
        sync_vision_events(get_engine(), root, files, full_rescan=True)
        return
    print(f"[DEBUG] Starting runtime-by-log processing. LOG_FOLDER={LOG_FOLDER}")
    run_once(engine=get_engine(), log_folder=LOG_FOLDER, force=True)


if __name__ == "__main__":
    main()
