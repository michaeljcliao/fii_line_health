"""Entry point and compatibility imports for the cobot log writer."""

from .cobot_runtime_writer.config import LOG_FOLDER
from .cobot_runtime_writer.storage import get_engine
from .cobot_runtime_writer.sync import (
    run_once as run_once,
)


def main():
    print(f"[DEBUG] Starting runtime-by-log processing. LOG_FOLDER={LOG_FOLDER}")
    run_once(engine=get_engine(), log_folder=LOG_FOLDER, force=True)


if __name__ == "__main__":
    main()
