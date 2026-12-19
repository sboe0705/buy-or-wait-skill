"""Unit tests for buy-or-wait/scripts/analyze.py (live candle handling).

Run with: python3 -m pytest tests -q
"""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "buy-or-wait" / "scripts" / "analyze.py"
spec = importlib.util.spec_from_file_location("analyze", SCRIPT)
analyze = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analyze)

BASE = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)  # Xetra open 09:00 Berlin


def ts(dt):
    return int(dt.timestamp())


def make_payload(symbol, instrument_type, tz_name, candles, live_price, market_time,
                 day_high=None, day_low=None, gmtoffset=None):
    """candles: list of (datetime, close); close=None simulates a Yahoo row with close=None.
    market_time=None omits regularMarketTime from meta."""
    meta = {
        "symbol": symbol,
        "longName": symbol,
        "instrumentType": instrument_type,
        "currency": "EUR",
        "exchangeTimezoneName": tz_name,
        "fullExchangeName": "Test Exchange",
        "regularMarketPrice": live_price,
    }
    if market_time is not None:
        meta["regularMarketTime"] = ts(market_time)
    if day_high is not None:
        meta["regularMarketDayHigh"] = day_high
    if day_low is not None:
        meta["regularMarketDayLow"] = day_low
    if gmtoffset is not None:
        meta["gmtoffset"] = gmtoffset
    closes = [c for _, c in candles]
    return {"chart": {"result": [{
        "meta": meta,
        "timestamp": [ts(t) for t, _ in candles],
        "indicators": {"quote": [{
            "close": closes,
            "high": [None if c is None else c * 1.01 for c in closes],
            "low": [None if c is None else c * 0.99 for c in closes],
        }]},
    }], "error": None}}


def run(monkeypatch, payload, symbol, as_of=None):
    monkeypatch.setattr(analyze, "fetch_json", lambda url: payload)
    monkeypatch.setattr(analyze, "fetch_earnings", lambda s: None)  # no network in unit tests
    return analyze.analyze(symbol, as_of=as_of)


def history(last_day, last_close, days=260, anchor=BASE):
    """Daily candles ending on last_day; all closes 100.0 except the last one."""
    candles = [(anchor - timedelta(days=d), 100.0) for d in range(days - 1, -1, -1)]
    candles[-1] = (last_day, last_close)
    return candles


def test_appends_live_candle_when_last_candle_is_from_previous_day(monkeypatch):
    # Yahoo still has close=None for 2026-12-17; last valid candle is 2026-12-16.
    candles = history(BASE, 124.04)
    candles.append((BASE + timedelta(days=1), None))
    payload = make_payload(
        "EUNL.DE", "ETF", "Europe/Berlin", candles,
        live_price=127.70, market_time=BASE + timedelta(days=1, hours=1),
        day_high=130.0, day_low=127.0,
    )
    out = run(monkeypatch, payload, "EUNL.DE")

    dq = out["data_quality"]
    assert dq["last_candle_date"] == "2026-12-16"
    assert dq["price_date"] == "2026-12-17"
    assert dq["appended_live_candle"] is True
    assert dq["dropped_null_rows"] == 1

    # Both days in the history: 1_day = live price (17th) / close of the 16th - 1
    assert out["performance_pct"]["1_day"] == round((127.70 / 124.04 - 1) * 100, 1)
    assert out["last_30_closes"][-1] == 127.7
    assert out["last_30_closes"][-2] == 124.04
    assert out["price"] == 127.7
    # Day high/low from meta are used for the appended candle
    assert out["range"]["high_52w"] == 130.0


def test_same_day_replaces_last_close_like_before(monkeypatch):
    # Last candle and live price are both on 2026-12-17.
    last_day = BASE + timedelta(days=1)
    candles = history(BASE, 124.04)
    candles.append((last_day, 126.00))
    payload = make_payload(
        "EUNL.DE", "ETF", "Europe/Berlin", candles,
        live_price=127.70, market_time=last_day + timedelta(hours=4),
    )
    out = run(monkeypatch, payload, "EUNL.DE")

    dq = out["data_quality"]
    assert dq["last_candle_date"] == "2026-12-17"
    assert dq["price_date"] == "2026-12-17"
    assert dq["appended_live_candle"] is False
    assert dq["dropped_null_rows"] == 0

    # Old behavior: live price overwrites the last close of the same day
    assert out["last_30_closes"][-1] == 127.7
    assert out["last_30_closes"][-2] == 124.04
    assert out["performance_pct"]["1_day"] == round((127.70 / 124.04 - 1) * 100, 1)
    assert out["price"] == 127.7


def test_crypto_same_utc_day_is_unchanged(monkeypatch):
    # BTC-EUR: daily candles at 00:00 UTC, live price later the same UTC day.
    midnight = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    candles = history(midnight, 88000.0, anchor=midnight)
    candles[-2] = (midnight - timedelta(days=1), 87000.0)
    payload = make_payload(
        "BTC-EUR", "CRYPTOCURRENCY", "UTC", candles,
        live_price=89000.0, market_time=midnight + timedelta(hours=15),
    )
    out = run(monkeypatch, payload, "BTC-EUR")

    dq = out["data_quality"]
    assert dq["last_candle_date"] == "2026-12-17"
    assert dq["price_date"] == "2026-12-17"
    assert dq["appended_live_candle"] is False

    # No duplicate day: live price replaces today's candle close
    assert out["last_30_closes"][-1] == 89000.0
    assert out["last_30_closes"][-2] == 87000.0
    assert out["performance_pct"]["1_day"] == round((89000.0 / 87000.0 - 1) * 100, 1)
    assert out["price"] == 89000.0


def test_as_of_is_unchanged(monkeypatch):
    candles = history(BASE, 124.04)
    candles.append((BASE + timedelta(days=1), None))
    payload = make_payload(
        "EUNL.DE", "ETF", "Europe/Berlin", candles,
        live_price=127.70, market_time=BASE + timedelta(days=1, hours=1),
    )
    out = run(monkeypatch, payload, "EUNL.DE", as_of="2026-12-16")

    dq = out["data_quality"]
    assert dq["last_candle_date"] == "2026-12-16"
    assert dq["price_date"] is None
    assert dq["appended_live_candle"] is False
    assert dq["dropped_null_rows"] == 1

    # Live price is ignored in --as-of mode
    assert out["price"] == 124.04
    assert out["last_30_closes"][-1] == 124.04
    assert out["performance_pct"]["1_day"] == round((124.04 / 100.0 - 1) * 100, 1)


def test_no_regular_market_time_falls_back_to_last_close(monkeypatch):
    # No regularMarketTime in meta: price_date is None, candle stays unchanged,
    # price falls back to the last close and price_time_utc uses the candle date.
    candles = history(BASE, 124.04)
    payload = make_payload(
        "EUNL.DE", "ETF", "Europe/Berlin", candles,
        live_price=127.70, market_time=None,
    )
    out = run(monkeypatch, payload, "EUNL.DE")

    dq = out["data_quality"]
    assert dq["last_candle_date"] == "2026-12-16"
    assert dq["price_date"] is None
    assert dq["appended_live_candle"] is False

    # Price falls back to the last close, not the live price from meta
    assert out["price"] == 124.04
    assert out["last_30_closes"][-1] == 124.04
    assert out["price_time_utc"].startswith("2026-12-16")


def test_stale_price_falls_back_to_newer_candle(monkeypatch):
    # price_date < last_candle_date: stale meta must not overwrite the newer candle,
    # price falls back to the newer close and price_time_utc uses the candle date.
    last_day = BASE + timedelta(days=1)
    candles = history(BASE, 100.0)
    candles.append((last_day, 126.00))
    payload = make_payload(
        "EUNL.DE", "ETF", "Europe/Berlin", candles,
        live_price=120.00,  # older price
        market_time=BASE,   # price_date = 2026-12-16 < last_candle_date = 2026-12-17
    )
    out = run(monkeypatch, payload, "EUNL.DE")

    dq = out["data_quality"]
    assert dq["last_candle_date"] == "2026-12-17"
    assert dq["price_date"] == "2026-12-16"
    assert dq["appended_live_candle"] is False

    # The newer candle (126.00) stays, price falls back to it (not the stale 120.00)
    assert out["price"] == 126.0
    assert out["last_30_closes"][-1] == 126.0
    assert out["last_30_closes"][-2] == 100.0
    assert out["price_time_utc"].startswith("2026-12-17")


def test_invalid_timezone_falls_back_to_gmtoffset(monkeypatch):
    # Invalid exchangeTimezoneName, gmtoffset provides the correct offset (Sydney +11h).
    # Without the gmtoffset fallback, UTC comparison would wrongly append a candle
    # for the same trading day (ASX opens 10:00 AEDT = 23:00 UTC previous day).
    # Yahoo daily candle for Sydney date 2026-01-15 is stamped at market open:
    #   2026-01-15 10:00 AEDT = 2026-01-14 23:00 UTC
    # Live price at 16:00 AEDT same day = 2026-01-15 05:00 UTC.
    candle_ts = datetime(2026, 1, 14, 23, 0, tzinfo=timezone.utc)   # = 2026-01-15 10:00 AEDT
    market_ts = datetime(2026, 1, 15, 5, 0, tzinfo=timezone.utc)    # = 2026-01-15 16:00 AEDT

    candles = [(candle_ts - timedelta(days=d), 100.0) for d in range(259, -1, -1)]
    candles[-1] = (candle_ts, 124.04)

    payload = make_payload(
        "BHP.AX", "EQUITY", "Invalid/Zone", candles,
        live_price=127.70, market_time=market_ts, gmtoffset=39600,
    )
    out = run(monkeypatch, payload, "BHP.AX")

    dq = out["data_quality"]
    # With gmtoffset fallback (+11h): both candle and price are on 2026-01-15 Sydney time.
    # Same day → overwrite, no append. With UTC fallback they would differ and wrongly append.
    assert dq["last_candle_date"] == "2026-01-15"
    assert dq["price_date"] == "2026-01-15"
    assert dq["appended_live_candle"] is False
    assert out["last_30_closes"][-1] == 127.7
    assert out["last_30_closes"][-2] == 100.0
    assert out["price"] == 127.7
