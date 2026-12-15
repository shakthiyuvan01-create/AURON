"""Live numbers AURON can look up: connection speed, coin and share prices, cricket.

Every answer is a measurement or a quoted market figure. If a source can't be
reached AURON says so; it never guesses a number.
"""
from __future__ import annotations

import statistics
import time
import xml.etree.ElementTree as ET
from typing import Callable

import requests

_HEADERS = {"User-Agent": "AURON-desktop-assistant/1.0"}
_SPEED_HOST = "https://speed.cloudflare.com"
_DOWNLOAD_BYTES = 25 * 1024 * 1024
_UPLOAD_BYTES = 8 * 1024 * 1024

_COIN_TICKERS = {
    "btc": "bitcoin", "eth": "ethereum", "sol": "solana", "doge": "dogecoin",
    "xrp": "ripple", "ada": "cardano", "bnb": "binancecoin", "matic": "matic-network",
    "dot": "polkadot", "ltc": "litecoin",
}


def _get(url: str, **kw) -> requests.Response:
    kw.setdefault("timeout", 10)
    resp = requests.get(url, headers=_HEADERS, **kw)
    resp.raise_for_status()
    return resp


def _mbps(byte_count: int, seconds: float) -> float:
    return byte_count * 8 / max(seconds, 1e-6) / 1_000_000


def measure_speed() -> str:
    rtts = []
    for _ in range(5):
        start = time.perf_counter()
        _get(f"{_SPEED_HOST}/__down", params={"bytes": 0}, timeout=5)
        rtts.append((time.perf_counter() - start) * 1000)

    start = time.perf_counter()
    got = 0
    with requests.get(f"{_SPEED_HOST}/__down", params={"bytes": _DOWNLOAD_BYTES},
                      headers=_HEADERS, timeout=30, stream=True) as resp:
        resp.raise_for_status()
        for block in resp.iter_content(chunk_size=64 * 1024):
            got += len(block)
    down = _mbps(got, time.perf_counter() - start)

    blob = bytes(_UPLOAD_BYTES)
    start = time.perf_counter()
    requests.post(f"{_SPEED_HOST}/__up", data=blob, headers=_HEADERS, timeout=30).raise_for_status()
    up = _mbps(len(blob), time.perf_counter() - start)

    return (f"Internet speed: {down:.1f} Mbps down, {up:.1f} Mbps up, "
            f"{statistics.median(rtts):.0f} ms ping (tested against Cloudflare).")


def coin_price(name: str) -> str:
    key = (name or "bitcoin").strip().lower().replace(" ", "-")
    coin = _COIN_TICKERS.get(key, key)
    data = _get("https://api.coingecko.com/api/v3/simple/price",
                params={"ids": coin, "vs_currencies": "usd,inr",
                        "include_24hr_change": "true"}).json().get(coin)
    if not data:
        return f"I don't know a coin called '{name}'. Try its full name, like ethereum."
    label = coin.replace("-", " ").title()
    move = data.get("usd_24h_change")
    tail = f", {move:+.2f}% in the last 24 hours" if isinstance(move, (int, float)) else ""
    inr = f" (₹{data['inr']:,.0f})" if "inr" in data else ""
    return f"{label} is ${data['usd']:,.2f}{inr}{tail}."


def share_price(symbol: str) -> str:
    ticker = (symbol or "").strip().upper()
    if not ticker:
        return "Which stock? Give me its symbol, like AAPL, or TCS.NS for the NSE."
    resp = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
                        params={"range": "5d", "interval": "1d"}, headers=_HEADERS, timeout=10)
    if resp.status_code == 404:
        return f"There's no stock with the symbol {ticker}."
    resp.raise_for_status()
    found = (resp.json().get("chart") or {}).get("result") or []
    meta = found[0].get("meta", {}) if found else {}
    price = meta.get("regularMarketPrice")
    if price is None:
        return f"No current price is available for {ticker}."
    name = meta.get("longName") or meta.get("shortName") or ticker
    prior = meta.get("chartPreviousClose") or meta.get("previousClose")
    delta = f", {(price / prior - 1) * 100:+.2f}% since the last close" if prior else ""
    return f"{name} ({ticker}): {price:,.2f} {meta.get('currency', '')}{delta}."


def cricket_scores(limit: int = 5) -> str:
    feed = ET.fromstring(_get("https://static.cricinfo.com/rss/livescores.xml").content)
    matches = [" ".join((item.findtext("title") or "").split()) for item in feed.iter("item")]
    matches = [m for m in matches if m][:limit]
    if not matches:
        return "No cricket matches are live right now."
    return "Live cricket: " + "; ".join(matches) + "."


_KINDS: dict[str, tuple[str, ...]] = {
    "speed_test": ("speed_test", "speed", "internet_speed"),
    "crypto": ("crypto", "crypto_price", "coin"),
    "stock": ("stock", "stock_price", "share"),
    "cricket": ("cricket", "cricket_scores"),
}


def live_info(parameters: dict | None = None, player=None) -> str:
    args = parameters or {}
    asked = str(args.get("kind") or args.get("action") or "").strip().lower()
    kind = next((k for k, names in _KINDS.items() if asked in names), None)
    query = args.get("symbol") or args.get("query") or ""
    if kind == "speed_test" and player is not None and hasattr(player, "write_log"):
        try:
            player.write_log("SYS: Testing internet speed...")
        except Exception:
            pass
    actions: dict[str, Callable[[], str]] = {
        "speed_test": measure_speed,
        "crypto": lambda: coin_price(query or "bitcoin"),
        "stock": lambda: share_price(query),
        "cricket": cricket_scores,
    }
    if kind is None:
        return "Choose one of: speed_test, crypto, stock, cricket."
    try:
        return actions[kind]()
    except requests.RequestException as exc:
        return f"I couldn't reach the data source ({exc.__class__.__name__})."


TOOL = {
    "name": "live_info",
    "description": (
        "Live information: internet speed test (download, upload, latency), "
        "cryptocurrency price, stock price, and live cricket scores."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "kind": {"type": "STRING", "description": "speed_test | crypto | stock | cricket"},
            "symbol": {"type": "STRING", "description": "Coin name (bitcoin, ethereum) or stock symbol (AAPL, TCS.NS)"},
        },
        "required": ["kind"],
    },
    "handler": live_info,
}
