import argparse
from pathlib import Path
import json
import hashlib
from datetime import timezone
from decimal import Decimal
import pyarrow.parquet as pq
from .engine import Row, Funding, WALL
from .selection import evaluate_development

PINNED = {
    "spot": "b8fd1bfb6c899623679bf957d3638feffe0a68a6a14bc4305d4200aa1407ebd8",
    "perpetual": "e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909",
}

def load_pairs(spot_dir,perp_dir):
    spot=pq.read_table(spot_dir/'spot_candles.parquet',filters=[('close_time','<',WALL)]).to_pylist()
    swap=pq.read_table(perp_dir/'series'/'candles.parquet',filters=[('close_time','<',WALL)]).to_pylist()
    funding=pq.read_table(perp_dir/'series'/'funding.parquet',filters=[('settlement_time','<',WALL)]).to_pylist()
    pairs={}
    for symbol in ('BTC','ETH'):
        spot_by_open={r['open_time']:r for r in spot if r['inst_id']==f'{symbol}-USDT' and r['close_time']<WALL}
        swap_by_open={r['open_time']:r for r in swap if r['inst_id']==f'{symbol}-USDT-SWAP' and r['close_time']<WALL}
        rows=[]
        for opened in sorted(spot_by_open.keys() | swap_by_open.keys()):
            s=spot_by_open.get(opened); p=swap_by_open.get(opened)
            prior=rows[-1] if rows else None
            closed=opened+__import__('datetime').timedelta(hours=1)
            rows.append(Row(closed.replace(tzinfo=timezone.utc) if closed.tzinfo is None else closed,
                            Decimal(str(s['close'])) if s else (prior.spot_close if prior else Decimal(0)),
                            Decimal(str(p['close'])) if p else (prior.perp_close if prior else Decimal(0)),
                            Decimal(str(p['high'])) if p else (prior.perp_high if prior else Decimal(0)),
                            s is None or p is None or bool(s['is_masked']) or bool(p['is_masked'])))
        fs=[Funding(r['settlement_time'],Decimal(str(r['realized_rate']))) for r in funding
            if r['inst_id']==f'{symbol}-USDT-SWAP' and r['settlement_time']<WALL]
        pairs[symbol]=(rows,fs)
    return pairs

def main(argv=None,*,required_beats=951,seeds=None):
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
    report={"command":args.command,"status":"PREFLIGHT_OK"}
    if args.command=='evaluate-development':
        if args.output is None: p.error('--output is required')
        if args.spot_snapshot is None or args.perpetual_snapshot is None: p.error('snapshot directories are required')
        report=evaluate_development(load_pairs(args.spot_snapshot,args.perpetual_snapshot),seeds=seeds,required_beats=required_beats)
        args.output.mkdir(parents=True,exist_ok=True); (args.output/'development_evaluation.json').write_text(json.dumps(report,sort_keys=True)+'\n')
    print(json.dumps(report,sort_keys=True))

if __name__ == "__main__": main()
