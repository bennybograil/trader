from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from trader.alpaca_api import AlpacaDashboardService
from trader.config import ConfigError, Settings, load_settings
from trader.dashboard import (
    chart_size_for_widget,
    is_selectable_watchlist_symbol,
    placeholder_cells,
    resolve_watchlist_selection,
    watchlist_row_index,
)


class FakeTradingClient:
    def get_account(self):
        return SimpleNamespace(
            status="ACTIVE",
            cash="1000.50",
            buying_power="2000.00",
            equity="1100.50",
            last_equity="1000.00",
            portfolio_value="1100.50",
        )

    def get_all_positions(self):
        return [
            SimpleNamespace(
                symbol="AAPL",
                qty="2",
                avg_entry_price="150.00",
                market_value="320.00",
                unrealized_pl="20.00",
                unrealized_plpc="0.0666",
            )
        ]

    def get_orders(self, filter=None):
        return [
            SimpleNamespace(
                symbol="AAPL",
                side="buy",
                order_type="market",
                type="market",
                qty="2",
                status="filled",
                submitted_at=datetime(2026, 3, 19, tzinfo=timezone.utc),
            )
        ]


class FakeMarketDataClient:
    def get_stock_latest_trade(self, request):
        timestamp = datetime(2026, 3, 19, tzinfo=timezone.utc)
        return {
            "AAPL": SimpleNamespace(price="172.35", timestamp=timestamp),
            "MSFT": SimpleNamespace(price="418.12", timestamp=timestamp),
        }

    def get_stock_bars(self, request):
        return SimpleNamespace(
            data={
                "AAPL": [
                    SimpleNamespace(close="170.0"),
                    SimpleNamespace(close="171.5"),
                    SimpleNamespace(close="172.35"),
                ]
            }
        )


class DashboardServiceTests(unittest.TestCase):
    def test_fetch_dashboard_snapshot_returns_expected_shapes(self) -> None:
        service = AlpacaDashboardService(
            settings=Settings("key", "secret"),
            trading_client=FakeTradingClient(),
            market_data_client=FakeMarketDataClient(),
            watchlist=("AAPL", "MSFT"),
        )

        snapshot = service.fetch_dashboard_snapshot(selected_symbol="AAPL")

        self.assertEqual(snapshot.account.status, "ACTIVE")
        self.assertEqual(snapshot.account.day_pl, 100.5)
        self.assertEqual(len(snapshot.positions), 1)
        self.assertEqual(snapshot.positions[0].symbol, "AAPL")
        self.assertEqual(len(snapshot.orders), 1)
        self.assertEqual(len(snapshot.watchlist), 2)
        self.assertEqual(snapshot.chart.symbol, "AAPL")
        self.assertEqual(snapshot.chart.points[-1], 172.35)

    def test_load_settings_raises_when_missing_env(self) -> None:
        with patch("trader.config.load_dotenv"):
            with patch.dict("os.environ", {}, clear=True):
                with self.assertRaises(ConfigError):
                    load_settings()

    def test_placeholder_cells_fills_remaining_columns(self) -> None:
        self.assertEqual(
            placeholder_cells(3, "No data"),
            ("No data", "", ""),
        )

    def test_chart_size_for_widget_rejects_tiny_panes(self) -> None:
        self.assertEqual(chart_size_for_widget(10, 5), (None, None))

    def test_chart_size_for_widget_clamps_large_panes(self) -> None:
        self.assertEqual(chart_size_for_widget(200, 80), (120, 30))

    def test_resolve_watchlist_selection_preserves_current_symbol(self) -> None:
        self.assertEqual(
            resolve_watchlist_selection("MSFT", ["AAPL", "MSFT", "NVDA"]),
            "MSFT",
        )

    def test_resolve_watchlist_selection_falls_back_to_first_symbol(self) -> None:
        self.assertEqual(
            resolve_watchlist_selection("TSLA", ["AAPL", "MSFT"]),
            "AAPL",
        )

    def test_resolve_watchlist_selection_clears_empty_or_placeholder_watchlist(self) -> None:
        self.assertIsNone(resolve_watchlist_selection("AAPL", []))
        self.assertIsNone(resolve_watchlist_selection("AAPL", ["Unavailable: API down"]))

    def test_watchlist_row_index_returns_matching_row(self) -> None:
        self.assertEqual(
            watchlist_row_index(
                [("AAPL", "$172.35", "2026-03-19"), ("MSFT", "$418.12", "2026-03-19")],
                "MSFT",
            ),
            1,
        )

    def test_is_selectable_watchlist_symbol_rejects_placeholder_text(self) -> None:
        self.assertTrue(is_selectable_watchlist_symbol("AAPL"))
        self.assertFalse(is_selectable_watchlist_symbol("Unavailable: API down"))


if __name__ == "__main__":
    unittest.main()
