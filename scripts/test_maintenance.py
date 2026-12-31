"""Focused regression tests for refresh and score-worklist maintenance."""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

import fetch_extended_data
from portfolio_data import (apply_missing_price_fallback,
                           apply_sheet_price_fallback, extract_cash_rows)
from score_companies import is_company_holding
import telegram_alert
from yahoo_symbols import yahoo_symbol_candidates


class _FastInfo:
    last_price = 100


class _FakeTicker:
    fast_info = _FastInfo()
    info = {}

    def history(self, period):
        return pd.DataFrame()


class MaintenanceTests(unittest.TestCase):
    def test_known_symbol_overrides_are_first(self):
        self.assertEqual(yahoo_symbol_candidates("SKFINDUS")[0], "SKFINDUS.NS")
        self.assertEqual(yahoo_symbol_candidates("PARKHOSPS")[0], "PARKHOSPS.BO")
        self.assertEqual(yahoo_symbol_candidates("MAFANG-E")[0], "MAFANG.NS")
        self.assertEqual(yahoo_symbol_candidates("KLBRENG")[0], "KLBRENG-B.NS")

    def test_non_company_holdings_are_not_scored(self):
        self.assertFalse(is_company_holding({"ticker": "Cash"}))
        self.assertFalse(is_company_holding({"ticker": "GOLDBEES", "holding_type": "Gold"}))
        self.assertFalse(is_company_holding({"ticker": "FUND", "holding_type": "MF"}))
        self.assertTrue(is_company_holding({"ticker": "CMSINFO", "sector": "Cash Management"}))

    def test_cash_rows_are_aggregated_and_removed(self):
        frame = pd.DataFrame([
            {"symbol": "Cash", "account": "A", "holding_type": "Cash", "present_value": 1000},
            {"symbol": "Cash", "account": "A", "holding_type": " cash ", "present_value": 250},
            {"symbol": "Cash", "account": "B", "holding_type": "Cash", "present_value": 500},
            {"symbol": "CMSINFO", "account": "A", "holding_type": "Stocks", "present_value": 900},
        ])

        holdings, cash = extract_cash_rows(frame)

        self.assertEqual(cash, {"A": 1250.0, "B": 500.0})
        self.assertEqual(holdings["symbol"].tolist(), ["CMSINFO"])

    def test_wrong_yahoo_price_uses_sheet_and_blanks_returns(self):
        entry = {
            "ltp": 200, "buy_avg": 80, "quantity": 10,
            "ret_1d": 5, "ret_1m": 30, "movers": "V",
        }

        changed = apply_sheet_price_fallback(entry, 100, ("ret_1d", "ret_1m", "movers"))

        self.assertTrue(changed)
        self.assertEqual(entry["ltp"], 100)
        self.assertEqual(entry["yf_ltp"], 200)
        self.assertEqual(entry["pnl_abs"], 200)
        self.assertEqual(entry["pnl_pct"], 25)
        self.assertIsNone(entry["ret_1d"])
        self.assertIsNone(entry["ret_1m"])
        self.assertIsNone(entry["movers"])

    def test_nan_yahoo_price_is_not_treated_as_wrong_security(self):
        entry = {"ltp": float("nan"), "buy_avg": 80, "quantity": 10, "ret_1m": 5}
        changed = apply_sheet_price_fallback(entry, 100, ("ret_1m",))
        self.assertFalse(changed)
        self.assertNotIn("price_suspect", entry)
        self.assertEqual(entry["ret_1m"], 5)

    def test_missing_yahoo_price_falls_back_to_sheet_without_suspect(self):
        entry = {"ltp": float("nan"), "buy_avg": 80, "quantity": 10}
        changed = apply_missing_price_fallback(entry, 100)
        self.assertTrue(changed)
        self.assertEqual(entry["ltp"], 100)
        self.assertEqual(entry["pnl_pct"], 25)
        self.assertNotIn("price_suspect", entry)
        self.assertEqual(entry["price_source"], "sheet_no_yf")

    def test_valid_yahoo_price_is_not_overwritten_by_sheet(self):
        entry = {"ltp": 250, "buy_avg": 80, "quantity": 10}
        self.assertFalse(apply_missing_price_fallback(entry, 100))
        self.assertEqual(entry["ltp"], 250)

    def test_final_partial_batch_is_saved(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stocks_path = os.path.join(temp_dir, "stocks.json")
            prices_path = os.path.join(temp_dir, "prices.json")
            with open(stocks_path, "w", encoding="utf-8") as f:
                json.dump([{"ticker": "SKFINDUS"}], f)

            with patch.object(fetch_extended_data, "STOCKS_PATH", stocks_path), \
                    patch.object(fetch_extended_data, "PRICES_PATH", prices_path), \
                    patch.object(fetch_extended_data.yf, "Ticker", return_value=_FakeTicker()):
                fetch_extended_data.fetch_all()

            self.assertTrue(os.path.exists(prices_path))
            with open(prices_path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), {})

    def test_premarket_blank_bar_still_gives_valid_returns_and_json(self):
        # Pre-market, Yahoo appends today's bar with no close; returns must use the last real close.
        closes = [100.0] * 4 + [110.0, 121.0, float("nan")]
        hist = pd.DataFrame({"Close": closes})
        self.assertEqual(fetch_extended_data.get_return(hist, 6), 21.0)
        with tempfile.TemporaryDirectory() as temp_dir:
            stocks_path = os.path.join(temp_dir, "stocks.json")
            prices_path = os.path.join(temp_dir, "prices.json")
            with patch.object(fetch_extended_data, "STOCKS_PATH", stocks_path), \
                    patch.object(fetch_extended_data, "PRICES_PATH", prices_path):
                fetch_extended_data.save_data([{"ticker": "X", "mcap_3y": float("nan")}],
                                              {"X": {"ret_1w": float("inf"), "ret_1m": 5.0}})
            for path in (stocks_path, prices_path):
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                self.assertNotIn("NaN", text)
                self.assertNotIn("Infinity", text)
            with open(prices_path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"X": {"ret_1w": None, "ret_1m": 5.0}})


class TelegramMoversTests(unittest.TestCase):
    def test_price_volume_message_shows_today_and_this_week_not_yesterday(self):
        held = [
            ("TODAYUP", {"ret_1d": 6.2, "vol_today_ratio": 2.0, "mv_yest": {"r": 7.0, "v": 4.0},
                         "movers": "V+P", "movers_w": "No", "ltp": 100, "quantity": 250}),
            ("YDAYONLY", {"ret_1d": 0.4, "vol_today_ratio": 0.9, "mv_yest": {"r": 10.2, "v": 39.0}, "movers_w": "No"}),
            ("WEEKUP", {"ret_1d": 1.0, "vol_today_ratio": 1.1, "ret_1w": 12.4, "vol_week_ratio": 1.8,
                        "movers_w": "\U0001f4c8", "ltp": 200, "quantity": 500}),
        ]
        messages, state = telegram_alert.weekday_messages(held, [], with_news=False)
        msg = messages[-1]
        self.assertIn("<b>TODAYUP</b>  \u20b90.2L  \u00b7  \U0001f7e2 +6.2%", messages[0])
        self.assertIn("<b>TODAY \u2014 0</b>", msg)
        self.assertNotIn("YDAYONLY", "\n".join(messages))
        self.assertNotIn("yday", "\n".join(messages))
        self.assertIn("<b>THIS WEEK \u2014 1</b>", msg)
        self.assertIn("<b>WEEKUP</b>  \u20b91.0L  \u00b7  \U0001f7e2 +12.4% on 1.8\u00d7 weekly vol  \U0001f4c8", msg)
        self.assertIn("\U0001f4c8 trending up", msg)
        self.assertLess(msg.index("TODAY \u2014"), msg.index("THIS WEEK \u2014"))
        self.assertTrue(any(entry.get("kind") == "weekly" and entry.get("tk") == "WEEKUP" for entry in state))
        repeated, _ = telegram_alert.weekday_messages(held, state, with_news=False)
        self.assertIn("TODAYUP", "\n".join(repeated))
        self.assertNotIn("WEEKUP", "\n".join(repeated))

    def test_weekly_movers_still_listed_when_nothing_moved_today(self):
        held = [("WEEKDN", {"ret_1d": -0.5, "vol_today_ratio": 0.8, "ret_1w": -9.1, "vol_week_ratio": 1.6,
                            "movers_w": "\U0001f4c9", "ltp": 100, "quantity": 200})]
        msg = telegram_alert.weekday_messages(held, [], with_news=False)[0][0]
        self.assertIn("No price + volume movers yet today.", msg)
        self.assertIn("<b>WEEKDN</b>  \u20b90.2L  \u00b7  \U0001f534 -9.1% on 1.6\u00d7 weekly vol  \U0001f4c9", msg)

    def test_large_position_down_across_periods_gets_priority_risk_row(self):
        held = [("LARGEDOWN", {"ltp": 200, "quantity": 1000, "ret_1d": -3.0, "ret_1w": -8.0,
                               "ret_1m": -12.0, "movers_w": "No"})]
        messages, state = telegram_alert.weekday_messages(held, [], with_news=False)
        self.assertIn("PRIORITY RISK", messages[0])
        self.assertIn("LARGEDOWN</b>  \u20b92.0L", messages[0])
        self.assertFalse(any(entry.get("kind") == "price" for entry in state))
        self.assertIn("LARGEDOWN", "\n".join(telegram_alert.weekday_messages(held, state, with_news=False)[0]))

    def test_price_move_is_included_on_each_refresh(self):
        held = [("REPEATER", {"ltp": 200, "quantity": 500, "ret_1d": 6.0,
                               "vol_today_ratio": 1.0, "movers_w": "No"})]
        first, _ = telegram_alert.weekday_messages(held, [], with_news=False)
        second, _ = telegram_alert.weekday_messages(held, [{"kind": "price", "tk": "REPEATER",
                                                            "d": "2026-12-31"}], with_news=False)
        self.assertIn("REPEATER", "\n".join(first))
        self.assertIn("REPEATER", "\n".join(second))

    def test_small_position_positive_volume_move_is_highlighted(self):
        held = [("SMALLGAIN", {"ltp": 100, "quantity": 250, "ret_1d": 6.2,
                               "vol_today_ratio": 2.0, "movers": "V+P", "movers_w": "No"})]
        messages, _ = telegram_alert.weekday_messages(held, [], with_news=False)
        self.assertIn("SMALL POSITION + HIGH-VOLUME GAIN", messages[0])
        self.assertIn("SMALLGAIN</b>  \u20b90.2L", messages[0])

    def test_company_specific_adverse_results_rank_ahead_of_generic_news(self):
        urgent = telegram_alert._news_priority("\U0001f3db", "ABC Ltd reports Q2 loss", "ABC", "ABC Ltd")
        generic = telegram_alert._news_priority("\U0001f5de", "Industry outlook and results update", "ABC", "ABC Ltd")
        self.assertGreater(urgent, generic)


if __name__ == "__main__":
    unittest.main()