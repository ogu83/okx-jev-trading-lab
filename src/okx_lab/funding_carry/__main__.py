import argparse
from pathlib import Path
import json

def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("preflight", "evaluate-development"):
        q = sub.add_parser(name)
        q.add_argument("--spot-manifest", type=Path, required=True)
        q.add_argument("--perpetual-manifest", type=Path, required=True)
    args = p.parse_args(argv)
    if not args.spot_manifest.is_file() or not args.perpetual_manifest.is_file():
        p.error("pinned spot and perpetual manifests are required")
    print(json.dumps({"command": args.command, "status": "SYNTHETIC_ONLY", "holdout": "UNTOUCHED"}))

if __name__ == "__main__": main()
