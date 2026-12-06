# Historical OKX market data for Stage 0, V1

**Approved.** Module `market-data` supplies the historical inputs for `signal-dataset` and `strategy-evaluation`. [Approved capability map](SPEC.md)

## Objective and gate

Acquire the **longest common available history** of hourly trade candles and realized funding for `BTC-USDT-SWAP` and `ETH-USDT-SWAP`. Probe back to the earliest advertised funding files around March 2022 and follow earlier official coverage if available. Three calendar years is the minimum passing span. Acquisition continues to the common source boundaries even after that minimum is met.

Freeze an as-of time at acquisition. Determine usable outer bounds for each required series from listing times, public REST and verified OKX archive contents. Intersect those bounds on the UTC hour grid, ending by the latest closed hour. Evaluate funding at settlements due within that interval. Record attempts beyond the boundaries, source errors, and any reason the intersection starts later than March 2022 or ends earlier than the last closed hour. Internal holes remain in the candidate window for validation. Shortening the window to remove a failing gap or an outage over budget is prohibited.

A pass requires a common half-open interval `[start, end)` of at least three calendar years, valid candles and realized funding, reconciled overlaps and the outage policy below. For example, `[2023-12-01, 2026-12-01)` contains 26,304 hourly slots per instrument before outage masking.

Instrument-level hourly open interest (OI) is optional. Include it as a Stage 1 feature only when both instruments have validated coverage across the requested interval. Otherwise record the affected dates and reason, and set `oi_feature_eligible=false` for the whole experiment. Keep the full candle and funding window. The independent `book-recorder` has no role in this gate.

## Sources and history limits

| Series | OKX REST source | Official file fallback |
|---|---|---|
| Trade candles | `GET /api/v5/market/history-candles`, per `instId`, `bar=1H`. OKX describes coverage in years without guaranteeing a specific start for hourly bars. Use completed bars (`confirm=1`). [Candlestick history](https://www.okx.com/docs-v5/en/#order-book-trading-market-data-get-candlesticks-history) | OKX Candlestick downloads, catalog module `2`. Aggregate one-minute trade candles into UTC hours. The catalog advertises candle files from July 2023. [Historical downloads](https://www.okx.com/historical-data) |
| Realized funding | `GET /api/v5/public/funding-rate-history`, per `instId`. Documented retention is up to three months, with up to 400 events per page. Map `fundingTime` and `realizedRate`. [Funding history](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate-history) | OKX Funding rate downloads, module `3`, advertised from March 2022. Use the instrument's settled rate and time. Verify the file column mapping against REST overlap before using older files. [Historical downloads](https://www.okx.com/historical-data) |
| Open interest | `GET /api/v5/rubik/stat/contracts/open-interest-history`, per `instId`, `period=1H`. OKX documents the latest 1,440 observations, about 60 days at this cadence, with up to 100 per page. [Contract OI history](https://www.okx.com/docs-v5/en/#trading-statistics-rest-api-get-contract-open-interest-history) | Check the official catalog for an instrument-level hourly OI file. Its published module list currently has no OI entry. If the catalog cannot extend coverage sufficiently, drop the feature. [OKX archive catalog](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-historical-market-data) |

At acquisition time, verify the documented funding and OI limits on **each** swap. Page backward through the retained window using the endpoint's older-record cursor (`after` for funding, `end` for OI). Probe just beyond that window. Record when the probe ran, parameters, response status, page count, oldest and newest observations, and the result outside the window. Distinguish an empty successful response from an API error or a repeated page. Retry transient failures with bounded backoff. An inconclusive probe stays visible in the report.

Discover official files with `GET /api/v5/public/market-data-history`, `instType=SWAP` and the relevant instrument families. Use monthly file listings for family-specific funding and split long searches into supported date ranges. Check exact instrument IDs in the files. Catalog start dates describe a product category. Only parsed and validated rows count toward either swap's coverage. [OKX archive discovery and parameters](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-historical-market-data)

For the period before the minute-candle archive, probe hourly REST. If it falls short, use OKX's instrument-specific tick trade files (module `1`, advertised from September 2021) where their completeness, ordering and volume units can be validated. Check reconstructed OHLCV against native production candles in an overlap. An empty file or a missing partition cannot establish a zero-volume hour. Record any remaining source boundary or unresolved gap. [OKX historical downloads](https://www.okx.com/historical-data)

## Documented exchange outages

Maintain a versioned list with UTC start and end (exclusive), affected instrument IDs, affected activity (trading or funding), and a dated OKX status notice or announcement with evidence of the actual interruption. Begin with an empty list until evidence supports an entry. A REST timeout, missing ZIP or scheduled maintenance notice without evidence of the interruption is insufficient. Include the list and its digest in each snapshot.

- Classify only the listed instrument, activity and interval as a known exchange gap. An interruption in trading does not waive a funding settlement unless the exchange also documents its suspension. Preserve any observed settlement for cash-flow accounting.
- Across the common window, merge overlapping or touching outage intervals in UTC. Simultaneous downtime on both swaps counts once. At most **24 hours total** and **12 hours for any continuous gap** are allowed, inclusive. Apply both limits to the original interval durations, including archive minutes. Report duration separately from the count of hourly rows masked. *Decision note (2026-12-05):* raised the continuous outage cap from 6 hours to 12 hours after Task 4 measured the sole trading interruption in the `[2022-03-01, 2026-12-05)` window (December 18, 2022 Alibaba Cloud HK outage, OKX-acknowledged) at 611 minutes (`10h 11m`) merged across both swaps; the 6-hour figure was an unmeasured placeholder, and the binding guards remain external OKX evidence plus minute-measured duration per interval.
- Publish a mask keyed by instrument and hour. A listed trading outage touching an hour makes that research bar unavailable, even when an exchange candle exists for the partial hour. Keep the raw evidence. Every missing archive minute must be accounted for individually. A covered missing minute masks its containing hour, while an unlisted missing minute in the same hour remains a data defect to resolve from another complete source or report as a failure.
- Keep features and labels null for the affected instrument and hour. Also null any feature whose lookback needs a masked bar and any label whose return horizon crosses it (for example, the `2022-12-18T07:00:00Z` next-hour return label entering the masked `08:00:00Z` outage hour). Never fill these values or train on them as a no-trade class. Downstream `strategy-evaluation` must also model the inability to exit an open position during a masked trading halt.

## Instrument specifications

With **each data snapshot**, save the unsigned production response from `GET /api/v5/public/instruments?instType=SWAP&instId=...` for each exact instrument. Record retrieval time, checksum, instrument ID, `ctVal`, `ctMult`, `tickSz`, `lotSz` and `listTime`. Also preserve `ctValCcy` for interpreting units and the raw representation of empty fields. Use listing time to bound coverage. [OKX public instruments](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-instruments)

For the entire selected window, build a dated change history from official instrument-specific notices and archived or previously captured instrument snapshots. Record instrument, field, previous and new value, effective UTC instant or bounded period, observation time and source evidence. Distinguish announced changes from confirmed effective values. If snapshots only bound a change, retain the uncertainty. Apply the documented terms at the observation date. Record sources searched and unresolved periods, and fail any required-series validation that depends on an unverified unit or multiplier. Today's settings alone cannot prove historical terms. [Example of an OKX parameter-change announcement](https://www.okx.com/help/okx-to-adjust-tick-size-and-trading-amount-precision-2023-06-26)

## Data and consumer contract

| Parquet series | Row key | Required fields and meaning |
|---|---|---|
| `candles` | `inst_id, open_time` | UTC hour start, `close_time` (exclusive), open, high, low, close in USDT, and volume in contracts. A bar can enter features from its close onward. |
| `funding` | `inst_id, settlement_time` | UTC settlement time and signed, realized rate as a fraction of position notional. A positive rate is a payment by a long. Preserve negative and zero rates. A realized rate is unavailable as a feature before settlement. |
| `open_interest` | `inst_id, observation_time` | UTC observation time and OI in contracts at hourly resolution. Record the source interval and when the observation can first enter an hourly feature. |

Each published row must trace to a REST response or downloaded file through the snapshot manifest. Record the endpoint and query or file name and URL, retrieval time, source checksum, instrument, date range and parser/schema version. Use UTC timestamps and preserve source numeric precision for overlap checks.

- **Candles.** Native confirmed production REST 1H bars are the primary candle source. Validate the hourly grid, positive finite prices, OHLC ordering and nonnegative volume on observed bars. Complete 60-minute archive hours (from July 2023 onward) cross-check the overlap only, and missing archive minutes in that overlap do not fail the gate. On complete cross-check hours, any OHLC price mismatch is an error; a volume difference `<= 0.01%` (`abs(rest_vol - arch_vol) / max(rest_vol, arch_vol) <= 0.0001`) with exact OHLC is a logged warning on the primary REST bar; a larger volume difference (`> 0.01%`) is an error. Publish the outage mask alongside the series. Report known outages, cross-check warnings and unexplained missing hours separately.
- **Funding.** Compare events with the instrument's effective OKX settlement schedule for each period, including the window edges. Record the supporting schedule evidence, including dated interval changes. Fetch adjacent events outside the window when needed to check a boundary. An unexplained skipped settlement or unverifiable cadence leaves required coverage incomplete. Never synthesize a zero or carry a rate forward as a payment.
- **Overlap and retries.** Collapse equal observations with the same key after unit and timestamp normalization. Record conflicting values and their sources. An unresolved conflict invalidates the affected series. An interrupted or repeated run must preserve the last validated snapshot and produce identical normalized rows for identical inputs.
- **Report.** For each series and instrument, give probed and observed bounds, expected and actual counts, unknown gaps, duplicates, conflicts and source by date range. Identify the longest common interval, source-limit evidence, archive outcomes, instrument snapshot and change history, outage evidence, total and longest outage, masked hours, OI eligibility and overall `PASS` or `FAIL`. Stage 1 consumes only a named passing snapshot. A failed attempt must still produce a diagnostic report.

## Commands and project structure

Target environment is Windows PowerShell and Python 3.11. Use `python-okx` 0.4.x for OKX REST, PyArrow for Parquet, and pytest for offline tests. Pin Python 3.11-compatible package versions in the implementation's project metadata. The following commands define the proposed CLI and verification workflow from the repository root.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q tests/market_data
.\.venv\Scripts\python.exe -m okx_lab.market_data fetch --window longest-common --snapshot stage-0-first --store data/okx
.\.venv\Scripts\python.exe -m okx_lab.market_data verify --snapshot stage-0-first --store data/okx --report runs/stage-0/coverage.json
```

`fetch` freezes the as-of time, discovers the longest common window and saves inputs for both instruments under the specified snapshot ID. Retries resume that acquisition. `verify` uses only that snapshot's saved inputs, including its outage list and contract changes. It writes the report and exits zero only on a gate pass. Record a real pass in `task_state.md` with its interval, snapshot ID and report path.

The public route comparison is an standalone observation. It requests the same closed BTC swap candles twice using the wire headers for SDK flags 0 and 1, requires comparable timestamps, and prints the OHLCV values and whether they match. Either observation is valid. The public production route supplies research data in both cases.

```powershell
.\.venv\Scripts\python.exe scripts/observe_candle_routes.py
```

| Proposed path | Contents |
|---|---|
| `src/okx_lab/market_data/` | Public-source adapters, normalization, coverage validation and CLI |
| `tests/market_data/` | Unit and integration tests with small REST and archive fixtures |
| `data/okx/` | Raw responses and files, snapshot manifests, Parquet series, instrument metadata and change history, versioned outage list and hourly mask |
| `runs/stage-0/` | Coverage report and diagnostics for a gate attempt |

## Code style

Use typed Python, snake_case names that identify units, and timezone-aware timestamps. Keep parsing independent of network and file access. For example, a source adapter maps a settled REST rate without converting a missing value into a payment.

```python
from decimal import Decimal


def parse_realized_rate(value: str) -> Decimal:
    rate = Decimal(value)
    if not rate.is_finite():
        raise ValueError("Expected a finite realized funding rate")
    return rate
```

## Testing and acceptance

| Verification | Expected result |
|---|---|
| Unit tests for UTC boundaries, leap day, minute aggregation, units and funding signs | Exact expected candle counts and OHLCV values. An incomplete hour, forecast-only funding row or missing scheduled event is identified. A documented funding interval change validates correctly. |
| Offline integration using paginated REST fixtures and archive files | Both series backfill beyond REST retention, identical overlaps collapse, conflicting values are reported, and an interrupted fetch can resume. An empty page, a repeated cursor and a service failure remain distinguishable. |
| Outage fixtures | Two separate 12-hour outages pass at exactly 24 hours total, and a single 12-hour outage passes at the continuous limit. An extra minute overall (`24h + 1m`) or within a single continuous gap (`12h + 1m`) fails. Overlapping BTC/ETH notices count once. A listed missing minute masks its hour, while an unrelated missing minute or instrument remains subject to validation. Consumer fixtures keep affected feature lookbacks and label horizons null (including a pre-halt hour whose forward label enters a masked hour). |
| Instrument snapshots and historical terms | Each instrument response includes the five specified fields in the snapshot evidence. A dated change inside the window gives distinct before/after values. A snapshot-only change with an unknown exact time retains its observed bounds. |
| Public routes | The opt-in comparison records OHLCV differences or equality for the same closed timestamps. An offline transport test must assert that the acquisition request is unsigned, routes to production and only writes production observations. |
| Common-window gate | A fixture extending past three years retains its entire common history. A shorter left boundary for one instrument is reported. Less than three common calendar years, an unexplained required gap or a required-series conflict fails. Short OI and an absent recorder leave the verdict independent of both. |
| Real acquisition, then offline verification | The report proves the longest available common span and the minimum gate using source probes, files, contract terms and outage evidence. Re-verifying the same snapshot reproduces counts and verdict. A fixture pass alone cannot advance Stage 1. |

## Boundaries and open questions

- **Always** acquire from unauthenticated public production endpoints (`flag="0"` in python-okx). Only the isolated comparison script sends the demo header. The repository's demo assertion applies to every client constructed with credentials. Validate REST data against the official historical series before combining sources.
- **Ask first** before changing the three-year gate, instrument universe, or source policy to admit paid or third-party data.
- **Never** use exchange keys, account or order endpoints, Jev, synthetic gap fills, forecast funding as realized funding, or simulated prices in the historical series.
- **Downstream scope.** The round-trip-cost-based no-trade labels and nulling of lookback features and forward labels touching masked outage hours (including `2022-12-18T07:00:00Z`) belong to `signal-dataset`. Multi-seed coin flips, funding on buy-and-hold, inability to exit open positions during a trading halt, maximum drawdown and trade counts belong to `strategy-evaluation`. Stage 1 uses no order-book features. Daily market cap and BTC dominance are deferred for V1. [Module responsibilities](SPEC.md)

**Open verification question.** How far back do production REST and official files jointly support both swaps, and which outages and contract changes affect that history? The Stage 0 acquisition and offline report establish the answer.
