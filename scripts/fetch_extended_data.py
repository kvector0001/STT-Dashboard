"""
fetch_extended_data.py — Fetches fundamental and historical return data
Updates stocks.json with fundamental data and prices.json with returns.
"""

import json
import math
import os
import time
from datetime import datetime, timezone, timedelta
import pandas as pd
import yfinance as yf

from yahoo_symbols import yahoo_symbol_candidates

# ── Paths ──────────────────────────────────────────────────────────────────
STOCKS_PATH = "stocks.json"
PRICES_PATH = "prices.json"


def _finite(obj):
    """Replace float NaN/Inf with None: browsers reject them in JSON (the dashboard then fails to load)."""
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_finite(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def save_data(stocks, prices):
    with open(STOCKS_PATH, "w", encoding="utf-8") as f:
        json.dump(_finite(stocks), f, indent=2, ensure_ascii=False, allow_nan=False)
    with open(PRICES_PATH, "w", encoding="utf-8") as f:
        json.dump(_finite(prices), f, indent=2, ensure_ascii=False, allow_nan=False)

def get_return(hist, days):
    # Before the market opens Yahoo adds today's bar with no close yet; use the last real closes.
    close = hist['Close'].dropna()
    if len(close) < days: return None
    current = close.iloc[-1]
    past = close.iloc[-days]
    if past == 0: return None
    return round(((current / past) - 1) * 100, 2)

def fetch_all():
    if not os.path.exists(STOCKS_PATH):
        print("❌ stocks.json not found.")
        return

    with open(STOCKS_PATH, "r", encoding="utf-8") as f:
        stocks = json.load(f)

    # We also need prices.json to update it
    if os.path.exists(PRICES_PATH):
        with open(PRICES_PATH, "r", encoding="utf-8") as f:
            prices = json.load(f)
    else:
        prices = {}

    print(f"🚀 Fetching extended data for {len(stocks)} stocks...")

    for i, stock in enumerate(stocks):
        ticker = stock["ticker"]
        t_obj = None
        for test_sym in yahoo_symbol_candidates(ticker, stock.get("nse_symbol")):
            try:
                candidate = yf.Ticker(test_sym)
                if candidate.fast_info.last_price > 0:
                    t_obj = candidate
                    break
            except Exception:
                continue

        if not t_obj:
            print(f"  [{(i+1):>3}/{len(stocks)}] ❌ {ticker} - Not found on Yahoo")
            continue

        print(f"  [{(i+1):>3}/{len(stocks)}] 📡 {ticker}...")

        try:
            # 1. Fundamentals
            info = t_obj.info
            stock["mcap_cr"] = round((info.get("marketCap", 0) or 0) / 10000000, 2)
            stock["pe"] = info.get("trailingPE")
            stock["roe"] = round((info.get("returnOnEquity", 0) or 0) * 100, 2)
            stock["ocf_cr"] = round((info.get("operatingCashflow", 0) or 0) / 10000000, 2)
            stock["debt_to_equity"] = info.get("debtToEquity")
            stock["eps"] = info.get("trailingEps")
            stock["book_value"] = info.get("bookValue")
            stock["div_yield"] = round((info.get("dividendYield", 0) or 0) * 100, 2)
            
            # Growth metrics
            stock["pat_cagr"] = round((info.get("earningsGrowth", 0) or 0) * 100, 2)
            stock["rev_cagr"] = round((info.get("revenueGrowth", 0) or 0) * 100, 2)

            # 2. Returns (Historical)
            hist = t_obj.history(period="max")
            if not hist.empty:
                prices_entry = prices.get(ticker, {})
                # ret_1d stays as fetch_prices set it (live quote vs previous close); bar-to-bar breaks when Yahoo skips a day.
                prices_entry["ret_1w"] = get_return(hist, 6)
                prices_entry["ret_1m"] = get_return(hist, 21)
                prices_entry["ret_6m"] = get_return(hist, 126)
                prices_entry["ret_1y"] = get_return(hist, 252)
                prices_entry["ret_2y"] = get_return(hist, 504)
                prices_entry["ret_3y"] = get_return(hist, 756)
                prices_entry["ret_4y"] = get_return(hist, 1008)
                prices_entry["ret_5y"] = get_return(hist, 1200)
                
                # MCap Growth 3Y is same as Ret 3Y for relative comparison
                stock["mcap_3y"] = prices_entry["ret_3y"]
                
                prices[ticker] = prices_entry

        except Exception as e:
            print(f"  [{(i+1):>3}/{len(stocks)}] ⚠️ {ticker} - Info error: {e}")

        # Save every 10 stocks for progress
        if (i+1) % 10 == 0:
            save_data(stocks, prices)
            print(f"  [Progress] Saved update at stock {i+1}")

    save_data(stocks, prices)
    print("  [Final] Saved all extended-data updates")

if __name__ == "__main__":
    fetch_all()
