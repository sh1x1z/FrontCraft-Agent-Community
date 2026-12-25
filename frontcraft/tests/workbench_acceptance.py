"""Temporary local-only browser fixture; no provider or console input."""

import sys
from pathlib import Path
from time import sleep

from apps.api.server import create_server
from tests.test_live_workbench import accepted


def simulated_confirmation(*args):
    sleep(0.6)
    return True


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "apps/workbench/dist"
    with create_server(sys.argv[1], port=int(sys.argv[2]), web_root=root,
                       terminal_confirm=simulated_confirmation, live_send=accepted) as server:
        server.serve_forever()
