#!/usr/bin/env python3
"""Read-only V4 multi-venue market scanner.

Ranks liquid/active instruments within each venue independently. It does NOT
create trade signals; V3.14 strategy analysis is a later adapter stage.
No API keys and no order-placement code are used.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from typing import Any

import requests

TIMEOUT = 20
USER_AGENT = "btc-analyzer-v4-market-scanner/0.1"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

BITPIN_BASE = "https://api.bitpin.org"
BINANCE_BASE = "https://data-api.binance.vision"
BYBIT_BASE = "https://api.bybit.com"
BINANCE_FUTURES_BASE = "https://fapi.binance.com"
OKX_BASE = "https://www.okx.com"
BITPIN_DIAGNOSTICS: dict[str, Any] = {}


def get_json(url: str, params: dict | None = None) -> Any:
    response = SESSION.get(url, params=params, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def unwrap_list(payload: Any) -> list[dict]:
    """Accept common REST envelope variants without assuming one schema."""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("results", "data", "list", "markets", "tickers"):
        value = payload.get(key)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
        if isinstance(value, dict):
            nested = unwrap_list(value)
            if nested:
                return nested
    # Some SDKs expose all tickers as {symbol: ticker_object}.
    if payload and all(isinstance(value, dict) for value in payload.values()):
        rows = []
        for symbol, value in payload.items():
            row = dict(value)
            row.setdefault("symbol", symbol)
            rows.append(row)
        return rows
    return []


def first_value(row: dict, keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def currency_code(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("code") or value.get("currency") or value.get("symbol")
    return str(value).upper() if value not in (None, "") else None


def canonical_symbol(value: Any) -> str:
    """Normalize documented Bitpin spellings without changing venue identity."""
    return str(value or "").strip().upper().replace("/", "_").replace("-", "_")


def as_float(value: Any) -> float | None:
    try:
        number = float(value)
        if math.isfinite(number) and number >= 0:
            return number
    except (TypeError, ValueError):
        pass
    return None


def as_signed_float(value: Any) -> float | None:
    try:
        number = float(value)
        if math.isfinite(number):
            return number
    except (TypeError, ValueError):
        pass
    return None


def normalize_record(venue: str, market_type: str, symbol: str,
                     last: Any, quote_volume: Any, change_pct: Any,
                     status: str = "UNKNOWN", quote: str | None = None) -> dict:
    return {
        "venue": venue,
        "market_type": market_type,
        "symbol": str(symbol).upper(),
        "quote": quote,
        "last_price": as_float(last),
        "quote_volume_24h": as_float(quote_volume),
        "change_24h_pct": _percent(change_pct),
        "status": status,
        "source_timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }


def _percent(value: Any) -> float | None:
    return as_signed_float(value)


def _fraction_to_percent(value: Any) -> float | None:
    number = as_signed_float(value)
    return None if number is None else number * 100.0


def okx_quote_turnover(base_volume: Any, last_price: Any) -> float | None:
    volume = as_float(base_volume)
    price = as_float(last_price)
    return volume * price if volume is not None and price is not None else None


def bitpin_scan() -> list[dict]:
    """Bitpin public spot markets. Unknown quote-volume schemas stay unranked."""
    markets_payload = get_json(f"{BITPIN_BASE}/api/v1/mkt/markets/")
    tickers_payload = get_json(f"{BITPIN_BASE}/api/v1/mkt/tickers/")
    markets = unwrap_list(markets_payload)
    tickers = unwrap_list(tickers_payload)

    ticker_by_symbol = {}
    for ticker in tickers:
        symbol = first_value(ticker, ("symbol", "market", "code", "name"))
        if symbol:
            ticker_by_symbol[canonical_symbol(symbol)] = ticker

    output = []
    matched_tickers = 0
    for market in markets:
        symbol = first_value(market, ("symbol", "market", "code", "name"))
        if not symbol:
            continue
        symbol = canonical_symbol(symbol)
        ticker = ticker_by_symbol.get(symbol, {})
        if ticker:
            matched_tickers += 1
        status_raw = first_value(market, ("status", "state", "is_active", "active", "tradable"))
        status = str(status_raw if status_raw is not None else "UNKNOWN").upper()

        quote = currency_code(first_value(market, ("quote", "quote_currency", "currency2", "quote_asset")))
        if not quote and "_" in symbol:
            quote = symbol.rsplit("_", 1)[-1]
        base = currency_code(first_value(market, ("base", "base_currency", "currency1", "base_asset")))

        last = first_value(ticker, ("last", "last_price", "price", "close")) or first_value(market, ("last", "last_price", "price"))
        qvol = first_value(ticker, (
            "quote_volume", "quoteVolume", "quote_volume_24h", "quoteVolume24h",
            "turnover", "turnover24h", "volume_quote",
        ))
        change = first_value(ticker, (
            "change_24h_pct", "priceChangePercent", "change_percent", "percentage",
        ))
        if change is None:
            daily_delta = as_signed_float(ticker.get("daily_change_price"))
            last_value = as_float(last)
            previous = last_value - daily_delta if last_value is not None and daily_delta is not None else None
            if previous is not None and previous > 0:
                change = daily_delta / previous * 100.0
        # Only accept clearly active/trading markets. Unknown state is retained
        # but flagged, not silently treated as tradable.
        output.append(normalize_record(
            "BITPIN", "SPOT", symbol, last, qvol, change, status, str(quote).upper() if quote else None
        ))
        output[-1]["base"] = base
    BITPIN_DIAGNOSTICS.clear()
    BITPIN_DIAGNOSTICS.update({
        "market_records": len(markets),
        "ticker_records": len(tickers),
        "matched_tickers": matched_tickers,
        "sample_ticker_fields": sorted(list(tickers[0].keys())) if tickers else [],
        "sample_ticker_values": tickers[0] if tickers else {},
        "btc_ticker_values": next((x for x in tickers if canonical_symbol(x.get("symbol")) == "BTC_IRT"), {}),
        "recognized_quote_turnover": sum(1 for row in output if row["quote_volume_24h"] is not None),
        "recognized_24h_change": sum(1 for row in output if row["change_24h_pct"] is not None),
    })
    return output


def binance_scan() -> list[dict]:
    info = get_json(f"{BINANCE_BASE}/api/v3/exchangeInfo")
    tickers = unwrap_list(get_json(f"{BINANCE_BASE}/api/v3/ticker/24hr"))
    ticker_by_symbol = {str(x.get("symbol", "")).upper(): x for x in tickers}
    output = []
    for market in info.get("symbols", []) if isinstance(info, dict) else []:
        if not isinstance(market, dict):
            continue
        if market.get("status") != "TRADING" or market.get("quoteAsset") != "USDT":
            continue
        symbol = str(market.get("symbol", "")).upper()
        ticker = ticker_by_symbol.get(symbol, {})
        output.append(normalize_record(
            "BINANCE", "SPOT", symbol, ticker.get("lastPrice"),
            ticker.get("quoteVolume"), ticker.get("priceChangePercent"),
            market.get("status", "UNKNOWN"), market.get("quoteAsset")
        ))
        output[-1]["base"] = market.get("baseAsset")
    return output


def binance_futures_scan() -> list[dict]:
    """Binance USD-M perpetual futures; never merged with spot records."""
    info = get_json(f"{BINANCE_FUTURES_BASE}/fapi/v1/exchangeInfo")
    tickers = unwrap_list(get_json(f"{BINANCE_FUTURES_BASE}/fapi/v1/ticker/24hr"))
    ticker_by_symbol = {str(x.get("symbol", "")).upper(): x for x in tickers}
    output = []
    for market in info.get("symbols", []) if isinstance(info, dict) else []:
        if not isinstance(market, dict):
            continue
        if market.get("status") != "TRADING":
            continue
        if market.get("contractType") != "PERPETUAL" or market.get("quoteAsset") != "USDT":
            continue
        symbol = str(market.get("symbol", "")).upper()
        ticker = ticker_by_symbol.get(symbol, {})
        output.append(normalize_record(
            "BINANCE", "USD_M_PERPETUAL", symbol, ticker.get("lastPrice"),
            ticker.get("quoteVolume"), ticker.get("priceChangePercent"),
            market.get("status", "UNKNOWN"), market.get("quoteAsset")
        ))
        output[-1]["base"] = market.get("baseAsset")
        output[-1]["contract_type"] = market.get("contractType")
    return output


def okx_swap_scan() -> list[dict]:
    """OKX USDT-settled perpetual swaps; public data, independent venue."""
    instruments_payload = get_json(f"{OKX_BASE}/api/v5/public/instruments", {"instType": "SWAP"})
    ticker_payload = get_json(f"{OKX_BASE}/api/v5/market/tickers", {"instType": "SWAP"})
    instruments = instruments_payload.get("data", []) if isinstance(instruments_payload, dict) else []
    tickers = ticker_payload.get("data", []) if isinstance(ticker_payload, dict) else []
    ticker_by_symbol = {str(x.get("instId", "")).upper(): x for x in tickers}
    output = []
    for market in instruments:
        if not isinstance(market, dict):
            continue
        symbol = str(market.get("instId", "")).upper()
        if market.get("state") != "live" or not symbol.endswith("-USDT-SWAP"):
            continue
        ticker = ticker_by_symbol.get(symbol, {})
        last = as_float(ticker.get("last"))
        base_volume = as_float(ticker.get("volCcy24h"))
        quote_turnover = okx_quote_turnover(base_volume, last)
        open_24h = as_float(ticker.get("open24h"))
        change_pct = ((last / open_24h) - 1.0) * 100.0 if last and open_24h else None
        output.append(normalize_record(
            "OKX", "USDT_PERPETUAL_SWAP", symbol, last, quote_turnover,
            change_pct, market.get("state", "UNKNOWN"), "USDT"
        ))
        output[-1]["base"] = market.get("baseCcy")
        output[-1]["base_volume_24h"] = base_volume
        output[-1]["volume_conversion"] = "volCcy24h (base units) × last price (USDT)"
        output[-1]["source_timestamp_ms"] = ticker.get("ts")
    return output


def bybit_scan() -> list[dict]:
    """Bybit linear USDT perpetuals; distinct from spot market data."""
    instruments = []
    cursor = None
    for _ in range(10):  # safety cap: at most 10,000 contracts
        params = {"category": "linear", "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        payload = get_json(f"{BYBIT_BASE}/v5/market/instruments-info", params)
        result = payload.get("result", {}) if isinstance(payload, dict) else {}
        instruments.extend(result.get("list", []))
        cursor = result.get("nextPageCursor") or None
        if not cursor:
            break

    ticker_payload = get_json(f"{BYBIT_BASE}/v5/market/tickers", {"category": "linear"})
    ticker_rows = ticker_payload.get("result", {}).get("list", []) if isinstance(ticker_payload, dict) else []
    ticker_by_symbol = {str(x.get("symbol", "")).upper(): x for x in ticker_rows}
    output = []
    for market in instruments:
        if not isinstance(market, dict):
            continue
        if market.get("status") != "Trading" or market.get("quoteCoin") != "USDT":
            continue
        symbol = str(market.get("symbol", "")).upper()
        ticker = ticker_by_symbol.get(symbol, {})
        output.append(normalize_record(
            "BYBIT", "LINEAR_PERPETUAL", symbol, ticker.get("lastPrice"),
            ticker.get("turnover24h"), _fraction_to_percent(ticker.get("price24hPcnt")),
            market.get("status", "UNKNOWN"), market.get("quoteCoin")
        ))
        output[-1]["base"] = market.get("baseCoin")
    return output


def rank_records(records: list[dict], limit: int = 10) -> tuple[list[dict], list[dict]]:
    """Rank only within a venue and market type; no fabricated cross-market score."""
    groups: dict[tuple[str, str, str | None], list[dict]] = {}
    for row in records:
        if str(row.get("status", "")).upper() not in ("TRADING", "TRUE", "ACTIVE", "1"):
            continue
        if not row.get("last_price") or row["last_price"] <= 0:
            continue
        key = (row["venue"], row["market_type"], row.get("quote"))
        groups.setdefault(key, []).append(row)

    ranked, unranked = [], []
    for key, rows in groups.items():
        eligible = [r for r in rows if r.get("quote_volume_24h") is not None]
        missing = [r for r in rows if r.get("quote_volume_24h") is None]
        unranked.extend(missing)
        if not eligible:
            continue
        # Rank by log quote-turnover percentile (70%) and absolute 24h move
        # percentile (30%). This is a liquidity/activity watchlist, not alpha.
        eligible.sort(key=lambda r: math.log1p(r["quote_volume_24h"]))
        for i, row in enumerate(eligible):
            row["_liq_pct"] = (i / max(1, len(eligible) - 1)) * 100
        vol_rows = [r for r in eligible if r.get("change_24h_pct") is not None]
        vol_rows.sort(key=lambda r: abs(r["change_24h_pct"]))
        for i, row in enumerate(vol_rows):
            row["_move_pct"] = (i / max(1, len(vol_rows) - 1)) * 100
        for row in eligible:
            move_score = row.get("_move_pct", 50.0)
            row["scanner_score"] = round(0.70 * row["_liq_pct"] + 0.30 * move_score, 2)
            row["rank_basis"] = "70% quote-turnover percentile + 30% absolute-24h-move percentile"
            row.pop("_liq_pct", None)
            row.pop("_move_pct", None)
            ranked.append(row)

    ranked.sort(key=lambda r: (r["venue"], r["market_type"], -r["scanner_score"]))
    for key in {(r["venue"], r["market_type"], r.get("quote")) for r in ranked}:
        group = [r for r in ranked if (r["venue"], r["market_type"], r.get("quote")) == key]
        for position, row in enumerate(group[:limit], 1):
            row["rank"] = position
    selected = [r for r in ranked if r.get("rank", 999999) <= limit]
    return selected, unranked


def build_report(limit: int = 10) -> dict:
    sources = {}
    all_records = []
    for name, function in (("BITPIN", bitpin_scan), ("BINANCE_SPOT", binance_scan), ("BINANCE_USDM", binance_futures_scan), ("OKX_SWAP", okx_swap_scan), ("BYBIT", bybit_scan)):
        try:
            rows = function()
            sources[name] = {"status": "OK", "markets_seen": len(rows)}
            all_records.extend(rows)
        except Exception as exc:  # isolate venue failure; other venues still run
            sources[name] = {"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}

    ranked, unranked = rank_records(all_records, limit=limit)
    unranked_summary = {}
    for row in unranked:
        key = "{}|{}|{}".format(row["venue"], row["market_type"], row.get("quote") or "UNKNOWN")
        unranked_summary[key] = unranked_summary.get(key, 0) + 1
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "READ_ONLY_MARKET_DISCOVERY_NO_TRADE_SIGNALS",
        "ranking_note": (
            "Ranks liquidity/activity within each venue+market type+quote only. "
            "It is not a directional signal, profitability estimate, or execution recommendation."
        ),
        "sources": sources,
        "bitpin_schema_diagnostics": dict(BITPIN_DIAGNOSTICS),
        "ranked_watchlist": ranked,
        "unranked_missing_quote_volume": {"counts_by_market": unranked_summary, "sample": unranked[:10]},
        "counts": {
            "ranked": len(ranked),
            "unranked_missing_quote_volume": len(unranked),
        },
    }


def write_markdown(report: dict, path: str) -> None:
    lines = [
        "# BTC Analyzer V4 — Market Scanner",
        "",
        f"Generated (UTC): {report['generated_at_utc']}",
        "",
        "> Read-only market discovery. Scanner score ranks liquidity/activity, not trading edge.",
        "",
        "## Data sources",
        "",
        "| Venue | Status | Markets seen |",
        "|---|---|---:|",
    ]
    for venue, info in report["sources"].items():
        lines.append(f"| {venue} | {info['status']} | {info.get('markets_seen', 0)} |")
        if info.get("error"):
            lines.append(f"<!-- {venue} error: {info['error']} -->")
    lines += ["", "## Ranked watchlists", ""]
    groups: dict[tuple[str, str, str | None], list[dict]] = {}
    for row in report["ranked_watchlist"]:
        groups.setdefault((row["venue"], row["market_type"], row.get("quote")), []).append(row)
    if not groups:
        lines.append("No ranked instruments. Check source responses and quote-volume fields.")
    for key, rows in groups.items():
        lines += [f"### {key[0]} — {key[1]} — {key[2] or 'quote unknown'}", "",
                  "| Rank | Symbol | Last | 24h quote turnover | 24h change | Score |",
                  "|---:|---|---:|---:|---:|---:|"]
        for row in rows:
            change = row.get("change_24h_pct")
            change_text = "n/a" if change is None else f"{change:.3f}%"
            lines.append(
                f"| {row['rank']} | {row['symbol']} | {row['last_price']} | "
                f"{row['quote_volume_24h']} | {change_text} | {row['scanner_score']:.2f} |"
            )
    lines += ["", "## Unranked Bitpin/venue records", "",
              f"Records missing a recognized quote-volume field: {report['counts']['unranked_missing_quote_volume']}", ""]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=int(os.getenv("SCANNER_LIMIT", "10")))
    parser.add_argument("--json", default="market_scanner.json")
    parser.add_argument("--markdown", default="market_scanner.md")
    args = parser.parse_args()
    if args.limit < 1 or args.limit > 100:
        parser.error("--limit must be between 1 and 100")

    report = build_report(limit=args.limit)
    with open(args.json, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    write_markdown(report, args.markdown)

    print(json.dumps({"sources": report["sources"], "counts": report["counts"]}, indent=2))
    print(f"JSON: {args.json}")
    print(f"Markdown: {args.markdown}")
    # Fail only if every venue failed; partial venue outages remain visible.
    return 1 if all(x["status"] != "OK" for x in report["sources"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
