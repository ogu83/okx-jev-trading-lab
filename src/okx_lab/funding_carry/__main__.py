import argparse
from pathlib import Path
import json
import hashlib

PINNED = {
    "spot": "b8fd1bfb6c899623679bf957d3638feffe0a68a6a14bc4305d4200aa1407ebd8",
    "perpetual": "e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909",
}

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
    if hashlib.sha256(args.spot_manifest.read_bytes()).hexdigest() != PINNED["spot"] or hashlib.sha256(args.perpetual_manifest.read_bytes()).hexdigest() != PINNED["perpetual"]:
        p.error("pinned spot and perpetual snapshot hashes do not match")
    print(json.dumps({"command": args.command, "status": "SYNTHETIC_ONLY", "holdout": "UNTOUCHED"}))

if __name__ == "__main__": main()
