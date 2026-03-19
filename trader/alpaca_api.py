from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable

from alpaca.common.enums import Sort
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest, StockLatestTradeRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import QueryOrderStatus
from alpaca.trading.requests import GetOrdersRequest

from trader.config import Settings, load_settings

DEFAULT_WATCHLIST = ("AAPL", "MSFT", "NVDA", "SPY", "TSLA")


@dataclass(frozen=True)
class AccountSnapshot:
    status: str
    cash: float
    buying_power: float
    equity: float
    portfolio_value: float
    day_pl: float
    day_pl_percent: float


@dataclass(frozen=True)
class PositionSnapshot:
    symbol: str
    quantity: float
    average_entry_price: float
    market_value: float
    unrealized_pl: float
    unrealized_pl_percent: float


@dataclass(frozen=True)
class OrderSnapshot:
    symbol: str
    side: str
    order_type: str
    quantity: float
    status: str
    submitted_at: datetime | None


@dataclass(frozen=True)
class WatchlistSnapshot:
    symbol: str
    price: float
    timestamp: datetime | None


@dataclass(frozen=True)
class ChartSnapshot:
    symbol: str
    points: list[float]


@dataclass(frozen=True)
class DashboardSnapshot:
    account: AccountSnapshot
    positions: list[PositionSnapshot]
    orders: list[OrderSnapshot]
    watchlist: list[WatchlistSnapshot]
    chart: ChartSnapshot | None
    refreshed_at: datetime


class AlpacaDashboardService:
    def __init__(
        self,
        settings: Settings,
        trading_client: TradingClient | None = None,
        market_data_client: StockHistoricalDataClient | None = None,
        watchlist: Iterable[str] | None = None,
    ) -> None:
        self.settings = settings
        self.watchlist = tuple(watchlist or DEFAULT_WATCHLIST)
        self.trading_client = trading_client or TradingClient(
            settings.alpaca_key_id,
            settings.alpaca_secret_key,
            paper=settings.paper,
        )
        self.market_data_client = market_data_client or StockHistoricalDataClient(
            settings.alpaca_key_id,
            settings.alpaca_secret_key,
        )

    @classmethod
    def from_env(cls, watchlist: Iterable[str] | None = None) -> "AlpacaDashboardService":
        return cls(load_settings(), watchlist=watchlist)

    def fetch_dashboard_snapshot(self, selected_symbol: str | None = None) -> DashboardSnapshot:
        account = self.get_account_snapshot()
        positions = self.list_positions()
        orders = self.list_recent_orders(limit=8)
        watchlist = self.get_watchlist_quotes(self.watchlist)

        chart_symbol = selected_symbol or (watchlist[0].symbol if watchlist else None)
        chart = self.get_symbol_chart(chart_symbol) if chart_symbol else None

        return DashboardSnapshot(
            account=account,
            positions=positions,
            orders=orders,
            watchlist=watchlist,
            chart=chart,
            refreshed_at=datetime.now(timezone.utc),
        )

    def get_account_snapshot(self) -> AccountSnapshot:
        account = self.trading_client.get_account()

        equity = _to_float(account.equity)
        last_equity = _to_float(account.last_equity)
        portfolio_value = _to_float(getattr(account, "portfolio_value", account.equity))
        day_pl = equity - last_equity
        day_pl_percent = (day_pl / last_equity * 100.0) if last_equity else 0.0

        return AccountSnapshot(
            status=str(account.status),
            cash=_to_float(account.cash),
            buying_power=_to_float(account.buying_power),
            equity=equity,
            portfolio_value=portfolio_value,
            day_pl=day_pl,
            day_pl_percent=day_pl_percent,
        )

    def list_positions(self) -> list[PositionSnapshot]:
        positions = self.trading_client.get_all_positions()
        rows = [
            PositionSnapshot(
                symbol=position.symbol,
                quantity=_to_float(position.qty),
                average_entry_price=_to_float(position.avg_entry_price),
                market_value=_to_float(position.market_value),
                unrealized_pl=_to_float(position.unrealized_pl),
                unrealized_pl_percent=_to_float(position.unrealized_plpc) * 100.0,
            )
            for position in positions
        ]
        return sorted(rows, key=lambda row: row.symbol)

    def list_recent_orders(self, limit: int = 8) -> list[OrderSnapshot]:
        request = GetOrdersRequest(
            status=QueryOrderStatus.ALL,
            limit=limit,
            direction=Sort.DESC,
        )
        orders = self.trading_client.get_orders(filter=request)
        return [
            OrderSnapshot(
                symbol=order.symbol or "-",
                side=str(order.side),
                order_type=str(order.order_type or order.type),
                quantity=_to_float(order.qty),
                status=str(order.status),
                submitted_at=order.submitted_at,
            )
            for order in orders
        ]

    def get_watchlist_quotes(self, symbols: Iterable[str]) -> list[WatchlistSnapshot]:
        symbol_list = list(symbols)
        if not symbol_list:
            return []

        request = StockLatestTradeRequest(
            symbol_or_symbols=symbol_list,
            feed=DataFeed.IEX,
        )
        latest_trades = self.market_data_client.get_stock_latest_trade(request)

        rows = []
        for symbol in symbol_list:
            trade = latest_trades.get(symbol)
            if trade is None:
                continue
            rows.append(
                WatchlistSnapshot(
                    symbol=symbol,
                    price=_to_float(trade.price),
                    timestamp=trade.timestamp,
                )
            )
        return rows

    def get_symbol_chart(self, symbol: str | None, days: int = 30) -> ChartSnapshot | None:
        if not symbol:
            return None

        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        request = StockBarsRequest(
            symbol_or_symbols=symbol,
            timeframe=TimeFrame.Day,
            start=start,
            end=end,
            feed=DataFeed.IEX,
        )
        bar_set = self.market_data_client.get_stock_bars(request)
        bars = list(bar_set.data.get(symbol, []))
        if not bars:
            return None
        return ChartSnapshot(symbol=symbol, points=[_to_float(bar.close) for bar in bars])


def _to_float(value: object) -> float:
    if value is None:
        return 0.0
    if isinstance(value, float):
        return value
    if isinstance(value, int):
        return float(value)
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        try:
            return float(Decimal(str(value)))
        except (InvalidOperation, ValueError):
            return 0.0
