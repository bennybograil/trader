from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Iterable

import plotext as plt
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Container
from textual.widgets import DataTable, Footer, Header, Static

from trader.alpaca_api import (
    AlpacaDashboardService,
    ChartSnapshot,
    DashboardSnapshot,
)
from trader.config import ConfigError


class DashboardApp(App[None]):
    CSS = """
    Screen {
        layout: vertical;
    }

    #grid {
        layout: grid;
        grid-size: 2 3;
        grid-columns: 1fr 1fr;
        grid-rows: auto 1fr 1fr;
        height: 1fr;
        padding: 1;
    }

    .panel {
        border: round $accent;
        padding: 0 1;
        margin: 0 1 1 0;
    }

    #account {
        column-span: 2;
        height: 6;
    }

    #positions {
        height: 1fr;
    }

    #watchlist {
        height: 1fr;
    }

    #orders {
        height: 1fr;
    }

    #chart {
        height: 1fr;
        overflow: hidden hidden;
    }
    """

    BINDINGS = [("r", "refresh", "Refresh"), ("q", "quit", "Quit")]

    def __init__(self) -> None:
        super().__init__()
        self.service: AlpacaDashboardService | None = None
        self.selected_symbol: str | None = None
        self.refresh_in_progress = False
        self.restoring_watchlist_selection = False
        self.last_error: str | None = None
        try:
            self.service = AlpacaDashboardService.from_env()
            if self.service.watchlist:
                self.selected_symbol = self.service.watchlist[0]
        except ConfigError as exc:
            self.last_error = str(exc)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container(id="grid"):
            yield Static(id="account", classes="panel")
            yield DataTable(id="positions", classes="panel")
            yield DataTable(id="watchlist", classes="panel")
            yield DataTable(id="orders", classes="panel")
            yield Static(id="chart", classes="panel")
        yield Footer()

    async def on_mount(self) -> None:
        self.title = "Paper Trading Dashboard"
        self.sub_title = "Alpaca Paper / Read Only"

        account = self.query_one("#account", Static)
        account.border_title = "Account"

        positions = self.query_one("#positions", DataTable)
        positions.border_title = "Positions"
        positions.cursor_type = "row"
        positions.zebra_stripes = True
        positions.add_columns("Symbol", "Qty", "Avg", "Mkt Value", "Unreal. P/L", "P/L %")

        watchlist = self.query_one("#watchlist", DataTable)
        watchlist.border_title = "Watchlist"
        watchlist.cursor_type = "row"
        watchlist.zebra_stripes = True
        watchlist.add_columns("Symbol", "Price", "Updated")

        orders = self.query_one("#orders", DataTable)
        orders.border_title = "Recent Orders"
        orders.cursor_type = "row"
        orders.zebra_stripes = True
        orders.add_columns("Symbol", "Side", "Type", "Qty", "Status", "Submitted")

        chart = self.query_one("#chart", Static)
        chart.border_title = "Chart"

        self.set_interval(10, self.refresh_data)
        await self.refresh_data()

    async def action_refresh(self) -> None:
        await self.refresh_data()

    async def refresh_data(self) -> None:
        if self.refresh_in_progress:
            return

        if self.service is None:
            self._render_error(self.last_error or "Dashboard is not configured.")
            return

        self.refresh_in_progress = True
        try:
            snapshot = await asyncio.to_thread(
                self.service.fetch_dashboard_snapshot,
                self.selected_symbol,
            )
        except Exception as exc:  # pragma: no cover - UI guardrail
            self.last_error = str(exc)
            self._render_error(f"Refresh failed: {exc}")
        else:
            self.last_error = None
            self._render_snapshot(snapshot)
        finally:
            self.refresh_in_progress = False

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id != "watchlist":
            return
        if self.restoring_watchlist_selection:
            return

        row = event.data_table.get_row_at(event.cursor_row)
        if row and is_selectable_watchlist_symbol(str(row[0])):
            symbol = str(row[0])
            if symbol != self.selected_symbol:
                self.selected_symbol = symbol
                self.run_worker(self.refresh_data(), group="refresh", exclusive=True)

    def _render_snapshot(self, snapshot: DashboardSnapshot) -> None:
        account = snapshot.account
        self.query_one("#account", Static).update(
            "\n".join(
                [
                    f"Status: {account.status}",
                    (
                        f"Cash {fmt_money(account.cash)}   Buying Power {fmt_money(account.buying_power)}   "
                        f"Equity {fmt_money(account.equity)}   Portfolio {fmt_money(account.portfolio_value)}"
                    ),
                    f"Day P/L {fmt_money(account.day_pl)} ({fmt_percent(account.day_pl_percent)})",
                    self._status_line(snapshot.refreshed_at, self.last_error),
                ]
            )
        )

        positions = self.query_one("#positions", DataTable)
        self._fill_table(
            positions,
            (
                (
                    row.symbol,
                    fmt_qty(row.quantity),
                    fmt_money(row.average_entry_price),
                    fmt_money(row.market_value),
                    fmt_money(row.unrealized_pl),
                    fmt_percent(row.unrealized_pl_percent),
                )
                for row in snapshot.positions
            ),
            empty_message="No open positions",
        )

        watchlist = self.query_one("#watchlist", DataTable)
        self._fill_watchlist(
            watchlist,
            [
                (
                    quote.symbol,
                    fmt_money(quote.price),
                    fmt_timestamp(quote.timestamp),
                )
                for quote in snapshot.watchlist
            ],
            empty_message="No watchlist data",
        )

        orders = self.query_one("#orders", DataTable)
        self._fill_table(
            orders,
            (
                (
                    order.symbol,
                    order.side,
                    order.order_type,
                    fmt_qty(order.quantity),
                    order.status,
                    fmt_timestamp(order.submitted_at),
                )
                for order in snapshot.orders
            ),
            empty_message="No recent orders",
        )

        chart_widget = self.query_one("#chart", Static)
        chart_widget.update(self._chart_renderable(snapshot.chart))

    def _render_error(self, message: str) -> None:
        self.query_one("#account", Static).update(
            "\n".join(
                [
                    "Status: unavailable",
                    "Credentials or API access are not ready.",
                    message,
                    self._status_line(None, message),
                ]
            )
        )
        self._fill_table(
            self.query_one("#positions", DataTable),
            (),
            empty_message=f"Unavailable: {message}",
        )
        self._fill_table(
            self.query_one("#watchlist", DataTable),
            (),
            empty_message=f"Unavailable: {message}",
        )
        self.selected_symbol = None
        self._fill_table(
            self.query_one("#orders", DataTable),
            (),
            empty_message=f"Unavailable: {message}",
        )
        self.query_one("#chart", Static).update("No chart data available.")

    def _chart_renderable(self, chart: ChartSnapshot | None) -> str | Text:
        if chart is None or not chart.points:
            return "No chart data available."

        chart_widget = self.query_one("#chart", Static)
        chart_width, chart_height = chart_size_for_widget(
            chart_widget.content_size.width or chart_widget.size.width,
            chart_widget.content_size.height or chart_widget.size.height,
        )
        if chart_width is None or chart_height is None:
            return "Pane too small for chart."

        plt.clf()
        plt.plotsize(chart_width, chart_height)
        plt.theme("clear")
        plt.plot(chart.points)
        plt.title(f"{chart.symbol} close")
        plt.xlabel("Recent sessions")
        plt.ylabel("Price")
        ansi_chart = plt.build()
        return Text.from_ansi(ansi_chart)

    def _fill_table(
        self,
        table: DataTable,
        rows: Iterable[tuple[str, ...]],
        *,
        empty_message: str,
    ) -> None:
        materialized_rows = list(rows)
        table.clear()
        if materialized_rows:
            for row in materialized_rows:
                table.add_row(*row)
            return
        table.add_row(*placeholder_cells(len(table.columns), empty_message))

    def _fill_watchlist(
        self,
        table: DataTable,
        rows: list[tuple[str, ...]],
        *,
        empty_message: str,
    ) -> None:
        target_symbol = resolve_watchlist_selection(
            self.selected_symbol,
            [row[0] for row in rows],
        )
        self._fill_table(table, rows, empty_message=empty_message)
        self.selected_symbol = target_symbol
        if target_symbol is None:
            return

        target_row = watchlist_row_index(rows, target_symbol)
        if target_row is None:
            return

        self.restoring_watchlist_selection = True
        try:
            table.move_cursor(row=target_row, animate=False, scroll=False)
        finally:
            self.restoring_watchlist_selection = False

    def _status_line(self, refreshed_at: datetime | None, error: str | None) -> str:
        refreshed = fmt_timestamp(refreshed_at)
        if error:
            return f"Last refresh {refreshed}   Error: {error}"
        return f"Last refresh {refreshed}   Watchlist chart follows selected row."


def fmt_money(value: float) -> str:
    return f"${value:,.2f}"


def fmt_percent(value: float) -> str:
    return f"{value:+.2f}%"


def fmt_qty(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return f"{value:.4f}"


def fmt_timestamp(value: datetime | None) -> str:
    if value is None:
        return "-"
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def placeholder_cells(column_count: int, message: str) -> tuple[str, ...]:
    if column_count <= 1:
        return (message,)
    return (message,) + tuple("" for _ in range(column_count - 1))


def resolve_watchlist_selection(
    selected_symbol: str | None,
    symbols: Iterable[str],
) -> str | None:
    symbol_list = [symbol for symbol in symbols if is_selectable_watchlist_symbol(symbol)]
    if not symbol_list:
        return None
    if selected_symbol in symbol_list:
        return selected_symbol
    return symbol_list[0]


def watchlist_row_index(rows: list[tuple[str, ...]], symbol: str) -> int | None:
    for index, row in enumerate(rows):
        if row and row[0] == symbol:
            return index
    return None


def is_selectable_watchlist_symbol(symbol: str) -> bool:
    return bool(symbol) and ":" not in symbol


def chart_size_for_widget(width: int, height: int) -> tuple[int | None, int | None]:
    usable_width = max(width - 2, 0)
    usable_height = max(height - 2, 0)
    if usable_width < 20 or usable_height < 8:
        return None, None
    return min(usable_width, 120), min(usable_height, 30)


def main() -> None:
    DashboardApp().run()
