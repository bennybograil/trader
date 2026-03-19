from trader.alpaca_api import AlpacaDashboardService


def main() -> None:
    service = AlpacaDashboardService.from_env()
    for quote in service.get_watchlist_quotes(service.watchlist):
        print(f"{quote.symbol}: ${quote.price:,.2f}")


if __name__ == "__main__":
    main()
