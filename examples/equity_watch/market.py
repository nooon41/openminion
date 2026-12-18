"""Daily Yahoo Finance price history with a bounded local cache."""

from datetime import datetime, timezone
import json
import math
import threading
import time
from zoneinfo import ZoneInfo

from .config import STOCKS
from .sources import SourceError, fetch


PERIODS = {"1mo", "3mo", "6mo", "1y"}


def parse_prices(payload, symbol):
    chart = payload["chart"]
    if chart.get("error") or not chart.get("result"):
        raise SourceError("Price history is unavailable for this stock")
    result = chart["result"][0]
    meta = result["meta"]
    if meta["symbol"] != symbol:
        raise SourceError("The price provider returned a different stock")
    market_timezone = ZoneInfo(meta["exchangeTimezoneName"])
    points = {}
    for timestamp, close in zip(
        result.get("timestamp", []), result["indicators"]["quote"][0]["close"]
    ):
        if close is None:
            continue
        if type(close) not in (float, int) or not math.isfinite(close) or close <= 0:
            raise SourceError("The price provider returned an invalid close")
        day = datetime.fromtimestamp(timestamp, market_timezone).date().isoformat()
        points[day] = {"date": day, "close": round(close, 4)}
    if len(points) < 2:
        raise SourceError("Not enough daily prices to draw a chart")
    return {
        "symbol": symbol,
        "currency": meta["currency"],
        "timezone": meta["exchangeTimezoneName"],
        "points": [points[day] for day in sorted(points)],
        "source": "Yahoo Finance",
        "source_url": f"https://finance.yahoo.com/quote/{symbol}/history/",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


class PriceHistory:
    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()

    def get(self, symbol, period):
        if symbol not in STOCKS or period not in PERIODS:
            raise ValueError("Unsupported stock or chart period")
        key = (symbol, period)
        with self.lock:
            cached = self.cache.get(key)
            if cached and time.monotonic() - cached[0] < 300:
                return cached[1]
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={period}&interval=1d"
            result = parse_prices(json.loads(fetch(url)), symbol)
            self.cache[key] = (time.monotonic(), result)
            return result
