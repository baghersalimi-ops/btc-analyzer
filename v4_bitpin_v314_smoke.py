#!/usr/bin/env python3
"""Live, read-only smoke test: Bitpin BTC/IRT candles through the V3.14 adapter."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

from v4_multi_symbol_adapter import analyze_bitpin_symbol


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTC_IRT")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--output", default="bitpin_v314_smoke.json")
    args = parser.parse_args()

    result = analyze_bitpin_symbol(args.symbol, args.limit)
    summary = {
        "status": "OK",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "schema_version": result["schema_version"],
        "venue": result["venue"],
        "market_type": result["market_type"],
        "symbol": result["symbol"],
        "quote_currency": result["quote_currency"],
        "data_source": result["data_source"],
        "candle_counts": result["candle_counts"],
        "market_decision": result["market_decision"],
        "directional_setup": result["directional_setup"],
        "route_decision": result["route_decision"],
        "trade_plan": result["trade_plan"],
        "final_route": result["final_route"],
        "short_research_candidate": result["short_research_candidate"],
        "execution_enabled": result["execution_enabled"],
        "position_sizing_performed": result["position_sizing_performed"],
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2, default=str)
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
