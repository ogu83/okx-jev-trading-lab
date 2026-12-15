"""Run the FC4 evaluation with sockets blocked and a durable time record."""
import argparse
import json
import socket
import traceback
from datetime import UTC, datetime
from pathlib import Path

from okx_lab.funding_carry.__main__ import main


def block_network(*args, **kwargs):
    raise RuntimeError("FC4 network access is disabled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path)
    args = parser.parse_args()
    socket.socket.connect = block_network
    socket.create_connection = block_network
    args.status.parent.mkdir(parents=True, exist_ok=True)
    record = {"started_utc": datetime.now(UTC).isoformat(), "state": "running"}
    args.status.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="ascii")
    try:
        main([
            "evaluate-development", "--spot-snapshot", "data/okx/snapshots/stage-0-spot",
            "--perpetual-snapshot", "data/okx/snapshots/stage-0-first",
            "--output", str(args.output),
        ])
    except BaseException:
        record.update(state="failed", traceback=traceback.format_exc())
        raise
    else:
        record["state"] = "completed"
    finally:
        record["ended_utc"] = datetime.now(UTC).isoformat()
        args.status.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="ascii")
