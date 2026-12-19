"""Unit tests for buy-or-wait/scripts/analyze.py (live candle handling + ISIN resolution).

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
                 day_high=None, day_low=None):
    """candles: list of (datetime, close); close=None simulates a Yahoo row with close=None."""
    meta = {
        "symbol": symbol,
        "longName": symbol,
        "instrumentType": instrument_type,
        "currency": "EUR",
        "exchangeTimezoneName": tz_name,
        "fullExchangeName": "Test Exchange",
        "regularMarketPrice": live_price,
        "regularMarketTime": ts(market_time),
    }
    if day_high is not None:
        meta["regularMarketDayHigh"] = day_high
    if day_low is not None:
        meta["regularMarketDayLow"] = day_low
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
    return analyze.analyze(symbol, as_of=as_of)


def history(last_day, last_close, days=260, tz=BASE):
    """Daily candles ending on last_day; all closes 100.0 except the last one."""
    candles = [(tz - timedelta(days=d), 100.0) for d in range(days - 1, -1, -1)]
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


def test_crypto_same_utc_day_is_unchanged(monkeypatch):
    # BTC-EUR: daily candles at 00:00 UTC, live price later the same UTC day.
    midnight = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    candles = history(midnight, 88000.0, tz=midnight)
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


# ---------- ISIN resolution tests ----------

def make_search_payload(quotes):
    """Build a Yahoo search API response from a list of quote dicts."""
    return {"quotes": quotes}


def quote(symbol, name, exch_disp=None, exch=None, quote_type="ETF"):
    return {
        "symbol": symbol,
        "longname": name,
        "shortname": name,
        "exchDisp": exch_disp,
        "exchange": exch,
        "quoteType": quote_type,
    }


def test_isin_regex():
    assert analyze.ISIN_RE.match("IE00B4L5Y983")
    assert analyze.ISIN_RE.match("IE00BKM4GZ66")
    assert analyze.ISIN_RE.match("US0378331005")
    assert not analyze.ISIN_RE.match("Rheinmetall")
    assert not analyze.ISIN_RE.match("AAPL")
    assert not analyze.ISIN_RE.match("EUNL.DE")
    assert not analyze.ISIN_RE.match("ie00b4l5y983")  # lowercase


def test_exchange_rank():
    # Non-US ISIN: .DE first, US last
    assert analyze._exchange_rank("EUNL.DE") == 0
    assert analyze._exchange_rank("SAN.F") == 1
    assert analyze._exchange_rank("ASML.AS") == 2
    assert analyze._exchange_rank("ENI.MI") == 3
    assert analyze._exchange_rank("MC.PA") == 4
    assert analyze._exchange_rank("IWDA.L") == 5
    assert analyze._exchange_rank("AAPL") == 6  # US, no suffix
    assert analyze._exchange_rank("BTC-EUR") == 6

    # US ISIN: US listing (no suffix) first
    assert analyze._exchange_rank("AAPL", is_us_isin=True) == -1
    assert analyze._exchange_rank("EUNL.DE", is_us_isin=True) == 1
    assert analyze._exchange_rank("IWDA.L", is_us_isin=True) == 6


def test_search_isin_sorts_de_first(monkeypatch):
    """ISIN query with .DE and .L hits: .DE comes first."""
    payload = make_search_payload([
        quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
        quote("EUNL.DE", "iShares Core MSCI World UCITS ETF", exch_disp="Xetra"),
    ])
    monkeypatch.setattr(analyze, "fetch_json", lambda url: payload)
    results = analyze.search("IE00B4L5Y983")
    assert results[0]["symbol"] == "EUNL.DE"
    assert results[1]["symbol"] == "IWDA.L"


def test_search_isin_retries_with_name_when_no_de(monkeypatch):
    """ISIN query with only .L hit: retry with name finds .DE listing."""
    calls = []

    def fake_fetch(url):
        calls.append(url)
        if "IE00BKM4GZ66" in url:
            # First search: only London listing
            return make_search_payload([
                quote("EIMI.L", "iShares Core MSCI EM IMI UCITS ETF", exch_disp="LSE"),
            ])
        # Retry with name: finds Xetra listing
        return make_search_payload([
            quote("EIMI.L", "iShares Core MSCI EM IMI UCITS ETF", exch_disp="LSE"),
            quote("IS3N.DE", "iShares Core MSCI EM IMI UCITS ETF", exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00BKM4GZ66")
    assert len(calls) == 2  # original + retry
    symbols = [r["symbol"] for r in results]
    assert "IS3N.DE" in symbols
    # .DE should be first after re-sort
    assert results[0]["symbol"] == "IS3N.DE"


def test_search_isin_retry_only_adds_matching_names(monkeypatch):
    """Retry with name should only add .DE hits with matching fund name."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        # Retry returns .DE hits, one matching, one different fund
        return make_search_payload([
            quote("EUNL.DE", "iShares Core MSCI World UCITS ETF", exch_disp="Xetra"),
            quote("SPXV.DE", "SPDR S&P 500 UCITS ETF", exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    symbols = [r["symbol"] for r in results]
    assert "EUNL.DE" in symbols
    assert "SPXV.DE" not in symbols  # different fund name, should be excluded


def test_search_non_isin_unchanged(monkeypatch):
    """Non-ISIN queries should not be re-sorted or retried."""
    payload = make_search_payload([
        quote("RHM.DE", "Rheinmetall AG", exch_disp="Xetra", quote_type="EQUITY"),
        quote("RNMBY", "Rheinmetall AG (OTC)", exch_disp="OTC", quote_type="EQUITY"),
    ])
    monkeypatch.setattr(analyze, "fetch_json", lambda url: payload)
    results = analyze.search("Rheinmetall")
    # Order unchanged (no sorting for non-ISIN)
    assert results[0]["symbol"] == "RHM.DE"
    assert results[1]["symbol"] == "RNMBY"


def test_resolve_isin_returns_best_candidate(monkeypatch):
    payload = make_search_payload([
        quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
        quote("EUNL.DE", "iShares Core MSCI World UCITS ETF", exch_disp="Xetra"),
    ])
    monkeypatch.setattr(analyze, "fetch_json", lambda url: payload)
    result = analyze.resolve_isin("IE00B4L5Y983")
    assert result["isin"] == "IE00B4L5Y983"
    assert result["symbol"] == "EUNL.DE"
    assert result["exchange"] == "Xetra"
    assert len(result["candidates"]) == 2


def test_resolve_isin_invalid_format():
    result = analyze.resolve_isin("not-an-isin")
    assert "error" in result
    assert "Invalid ISIN" in result["error"]


def test_resolve_isin_no_results(monkeypatch):
    monkeypatch.setattr(analyze, "fetch_json", lambda url: make_search_payload([]))
    result = analyze.resolve_isin("IE00B4L5Y983")
    assert "error" in result
    assert "No results" in result["error"]


def test_search_us_isin_prefers_us_listing(monkeypatch):
    """US ISIN query: US listing (AAPL) should come before .DE listing."""
    payload = make_search_payload([
        quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
        quote("AAPL", "Apple Inc.", exch_disp="NASDAQ", quote_type="EQUITY"),
    ])
    monkeypatch.setattr(analyze, "fetch_json", lambda url: payload)
    results = analyze.search("US0378331005")
    assert results[0]["symbol"] == "AAPL"
    assert results[1]["symbol"] == "APC.DE"


def test_search_us_isin_retries_for_us_listing(monkeypatch):
    """US ISIN with only .DE hit: retry with name finds US listing."""
    calls = []

    def fake_fetch(url):
        calls.append(url)
        if "US0378331005" in url:
            # First search: only Xetra listing
            return make_search_payload([
                quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
            ])
        # Retry with name: finds US listing
        return make_search_payload([
            quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
            quote("AAPL", "Apple Inc.", exch_disp="NASDAQ", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("US0378331005")
    assert len(calls) == 2  # original + retry
    symbols = [r["symbol"] for r in results]
    assert "AAPL" in symbols
    # US listing should be first
    assert results[0]["symbol"] == "AAPL"


def test_resolve_us_isin_returns_us_symbol(monkeypatch):
    payload = make_search_payload([
        quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
        quote("AAPL", "Apple Inc.", exch_disp="NASDAQ", quote_type="EQUITY"),
    ])
    monkeypatch.setattr(analyze, "fetch_json", lambda url: payload)
    result = analyze.resolve_isin("US0378331005")
    assert result["isin"] == "US0378331005"
    assert result["symbol"] == "AAPL"
    assert result["exchange"] == "NASDAQ"
