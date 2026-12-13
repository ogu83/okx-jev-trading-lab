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
        q.add_argument("--spot-manifest", type=Path)
        q.add_argument("--perpetual-manifest", type=Path)
        q.add_argument("--spot-snapshot", type=Path)
        q.add_argument("--perpetual-snapshot", type=Path)
        q.add_argument("--output", type=Path)
        q.add_argument("--spot-hash")
        q.add_argument("--perpetual-hash")
    args = p.parse_args(argv)
    spot=args.spot_manifest or ((args.spot_snapshot/'manifest.json') if args.spot_snapshot else None)
    perp=args.perpetual_manifest or ((args.perpetual_snapshot/'manifest.json') if args.perpetual_snapshot else None)
    if spot is None or perp is None or not spot.is_file() or not perp.is_file():
        p.error("pinned spot and perpetual manifests are required")
    spot_hash=args.spot_hash or PINNED['spot']; perp_hash=args.perpetual_hash or PINNED['perpetual']
    if hashlib.sha256(spot.read_bytes()).hexdigest() != spot_hash or hashlib.sha256(perp.read_bytes()).hexdigest() != perp_hash:
        p.error("pinned spot and perpetual snapshot hashes do not match")
    report={"command":args.command,"status":"SYNTHETIC_ONLY","holdout":"UNTOUCHED"}
    if args.command=='evaluate-development':
        if args.output is None: p.error('--output is required')
        args.output.mkdir(parents=True,exist_ok=True); (args.output/'development_evaluation.json').write_text(json.dumps(report,sort_keys=True)+'\n')
    print(json.dumps(report,sort_keys=True))

if __name__ == "__main__": main()
