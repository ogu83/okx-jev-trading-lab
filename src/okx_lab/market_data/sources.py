import time
from datetime import UTC, datetime

import httpx
from okx import consts
from okx.PublicData import PublicAPI


def read_public(client: httpx.Client, path: str, params: dict, sleep=time.sleep):
    """Keep empty successful pages distinguishable from exhausted or permanent errors."""
    entry = {"path": path, "params": dict(params), "at": datetime.now(UTC).isoformat()}
    failures = []
    response = None
    for attempt in range(1, 4):
        response = None
        entry.update(attempts=attempt, status=None)
        try:
            response = client.get(path, params=params, headers={"x-simulated-trading": "0"})
            entry["status"] = response.status_code
            response.raise_for_status()
            payload = response.json()
            if payload["code"] == "0" and isinstance(payload["data"], list):
                return dict(entry, data=payload["data"], failures=failures), response
            error = f"OKX {payload['code']}: {payload.get('msg', '')}"
            retry = payload["code"] in {"50011", "50013", "50026", "50040"}
        except httpx.HTTPStatusError as exc:
            error = str(exc)
            retry = response.status_code in {408, 429} or 500 <= response.status_code < 600
        except httpx.TransportError as exc:
            error, retry = str(exc), True
        except (KeyError, ValueError, TypeError) as exc:
            error, retry = f"Invalid response: {exc}", False
        failures.append(error)
        if not retry or attempt == 3:
            return dict(entry, error=error, failures=failures), response
        sleep(2 ** (attempt - 1))


def get_instrument_response(client: PublicAPI, inst_id: str) -> httpx.Response:
    # Preserve the original response body for the snapshot checksum.
    page, response = read_public(client, consts.INSTRUMENT_INFO, {"instType": "SWAP", "instId": inst_id})
    if "error" in page:
        raise ValueError(f"{inst_id}: {page['error']}")
    return response
