import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from okx.PublicData import PublicAPI

from .sources import get_instrument_response


INSTRUMENTS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP")
CONTRACT_FIELDS = ("ctVal", "ctMult", "tickSz", "lotSz", "listTime", "ctValCcy")


def contract_terms(payload: object, inst_id: str) -> dict[str, str]:
    if not isinstance(payload, dict) or payload.get("code") != "0":
        raise ValueError(f"OKX did not return a successful instrument response for {inst_id}")
    rows = payload.get("data")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError(f"Expected one instrument definition for {inst_id}")
    row = rows[0]
    if row.get("instType") != "SWAP" or row.get("instId") != inst_id:
        raise ValueError(f"Unexpected instrument in the response for {inst_id}")
    for field in CONTRACT_FIELDS:
        if not isinstance(row.get(field), str):
            raise ValueError(f"Missing or invalid {field} for {inst_id}")
    return {field: row[field] for field in CONTRACT_FIELDS}


def capture_instruments(store: Path, snapshot_id: str) -> Path:
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", snapshot_id)
        or snapshot_id.endswith(".")
        or PureWindowsPath(snapshot_id).is_reserved()
    ):
        raise ValueError(f"Invalid snapshot ID: {snapshot_id!r}")
    snapshots = store / "snapshots"
    snapshots.mkdir(parents=True, exist_ok=True)
    destination = snapshots / snapshot_id
    if destination.exists():
        raise FileExistsError(f"Snapshot already exists: {destination}")

    with TemporaryDirectory(dir=snapshots, prefix=".capture-") as temporary:
        staging = Path(temporary)
        (staging / "instruments").mkdir()
        entries = {}
        with PublicAPI(flag="0") as client:
            for inst_id in INSTRUMENTS:
                response = get_instrument_response(client, inst_id)
                retrieved_at = datetime.now(UTC).isoformat()
                terms = contract_terms(response.json(), inst_id)
                path = Path("instruments") / f"{inst_id}.json"
                (staging / path).write_bytes(response.content)
                entries[inst_id] = {
                    "terms": terms,
                    "retrieved_at": retrieved_at,
                    "url": str(response.request.url),
                    "path": path.as_posix(),
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                }
        manifest = {"schema_version": 1, "snapshot_id": snapshot_id, "instruments": entries}
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        staging.rename(destination)
    return destination / "manifest.json"
