"""Unit tests for buy-or-wait/scripts/analyze.py (live candle handling + ISIN resolution).

Run with: python3 -m pytest tests -q
"""

import importlib.util
import json
import urllib.error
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
    assert dq["dropped_null_rows"] == 0  # the null row is after the as-of day

    # Live price is ignored in --as-of mode
    assert out["price"] == 124.04
    assert out["last_30_closes"][-1] == 124.04
    assert out["performance_pct"]["1_day"] == round((124.04 / 100.0 - 1) * 100, 1)


def test_as_of_excludes_candles_after_the_cutoff(monkeypatch):
    # Yahoo treats period2 (00:00 UTC of the next day) as inclusive, so candles of
    # the next local day slip in: crypto/Tokyo at 00:00 UTC, Sydney at 23:00 UTC.
    cases = [
        ("BTC-EUR", "CRYPTOCURRENCY", "UTC", datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)),
        ("7203.T", "EQUITY", "Asia/Tokyo", datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)),
        ("BHP.AX", "EQUITY", "Australia/Sydney", datetime(2026, 12, 16, 23, 0, tzinfo=timezone.utc)),
    ]
    for symbol, kind, tz_name, next_day in cases:
        candles = history(next_day, 200.0, anchor=next_day)
        candles[-2] = (candles[-2][0], 110.0)
        payload = make_payload(symbol, kind, tz_name, candles, live_price=200.0,
                               market_time=next_day)
        out = run(monkeypatch, payload, symbol, as_of="2026-12-16")
        assert out["data_quality"]["last_candle_date"] == "2026-12-16", symbol
        assert out["price"] == 110.0, symbol

        # Without --as-of the latest candle is still used
        out = run(monkeypatch, payload, symbol)
        assert out["data_quality"]["last_candle_date"] == "2026-12-17", symbol
        assert out["price"] == 200.0, symbol


# ---------- Filling missing daily closes from hourly data ----------

DEC_22 = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
HOURLY = [  # (datetime, close); high/low are close * 1.01 / 0.99 (see make_payload)
    (datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc), 131.0),
    (datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc), 130.08),
    (datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc), None),
    (datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc), 129.0),
    (datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc), 130.615),
]


def gap_candles(null_days=(18, 21)):
    """Weekday candles up to 2026-12-22 with close=None on the given December days."""
    days = [DEC_22 - timedelta(days=d) for d in range(364, -1, -1)]
    candles = [(d, 100.0) for d in days if d.weekday() < 5]
    candles[-1] = (DEC_22, 130.275)
    nulls = {datetime(2026, 12, n).date() for n in null_days}
    return [(d, None if d.date() in nulls else c) for d, c in candles]


def run_gaps(monkeypatch, candles, hourly=HOURLY, as_of="2026-12-22", now=None,
             market_time=None, edit=None):
    """Run analyze() with separate daily/hourly responses; returns (output, requested URLs)."""
    daily = make_payload("EUNL.DE", "ETF", "Europe/Berlin", candles, 130.275,
                         market_time or DEC_22 + timedelta(hours=8))
    if edit:
        edit(daily["chart"]["result"][0])
    urls = []

    def fake_fetch(url):
        urls.append(url)
        if "interval=60m" not in url:
            return daily
        if isinstance(hourly, Exception):
            raise hourly
        return make_payload("EUNL.DE", "ETF", "Europe/Berlin", hourly, 130.275, DEC_22)

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    monkeypatch.setattr(analyze, "fetch_earnings", lambda s: None)
    monkeypatch.setattr(analyze, "_now", lambda: now or DEC_22 + timedelta(hours=8))
    return analyze.analyze("EUNL.DE", as_of=as_of), urls


def test_null_closes_are_filled_from_hourly_data(monkeypatch):
    for as_of in ("2026-12-22", None):
        out, urls = run_gaps(monkeypatch, gap_candles(), as_of=as_of)
        dq = out["data_quality"]
        assert dq["filled_from_intraday"] == ["2026-12-18", "2026-12-21"]
        assert dq["missing_recent_dates"] == []
        assert dq["dropped_null_rows"] == 0
        assert out["last_30_closes"][-4:] == [100.0, 130.08, 130.62, 130.28]
        assert out["performance_pct"]["1_day"] == -0.3
        assert out["range"]["high_52w"] == round(131.0 * 1.01, 2)  # hourly maximum
        assert len(urls) == 2

        if as_of:
            start = ts(datetime(2026, 11, 17, tzinfo=timezone.utc))
            end = ts(datetime(2026, 12, 23, tzinfo=timezone.utc))
            assert f"period1={start}&period2={end}" in urls[1]
        else:
            assert "range=1mo" in urls[1]


def test_failed_hourly_request_keeps_gaps_visible(monkeypatch):
    out, urls = run_gaps(monkeypatch, gap_candles(), hourly=urllib.error.URLError("boom"))
    dq = out["data_quality"]
    assert dq["filled_from_intraday"] == []
    assert dq["missing_recent_dates"] == ["2026-12-18", "2026-12-21"]
    assert dq["dropped_null_rows"] == 2
    assert out["last_30_closes"][-2:] == [100.0, 130.28]
    assert len(urls) == 2


def test_day_without_hourly_data_stays_missing(monkeypatch):
    out, _ = run_gaps(monkeypatch, gap_candles(), hourly=HOURLY[:3])
    dq = out["data_quality"]
    assert dq["filled_from_intraday"] == ["2026-12-18"]
    assert dq["missing_recent_dates"] == ["2026-12-21"]
    assert dq["dropped_null_rows"] == 1


def test_no_extra_request_without_recent_weekday_gaps(monkeypatch):
    # No null rows at all
    out, urls = run_gaps(monkeypatch, gap_candles(null_days=()))
    assert len(urls) == 1
    assert out["data_quality"]["filled_from_intraday"] == []
    assert out["data_quality"]["missing_recent_dates"] == []

    # Null rows only on a weekend and outside the 30-day window
    candles = gap_candles(null_days=())
    candles[10] = (candles[10][0], None)
    candles.insert(-2, (datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc), None))
    out, urls = run_gaps(monkeypatch, candles)
    assert len(urls) == 1
    assert out["data_quality"]["missing_recent_dates"] == []
    assert out["data_quality"]["dropped_null_rows"] == 2


def test_live_day_and_unopened_day_are_not_gaps(monkeypatch):
    candles = gap_candles(null_days=(22,))
    # Live price from today: added as live candle, not as a gap
    out, urls = run_gaps(monkeypatch, candles, as_of=None)
    assert len(urls) == 1
    assert out["data_quality"]["appended_live_candle"] is True
    assert out["data_quality"]["missing_recent_dates"] == []

    # Before the market opens: latest trade is from the previous day
    out, urls = run_gaps(monkeypatch, candles, as_of=None, now=DEC_22 - timedelta(hours=2),
                         market_time=datetime(2026, 12, 21, 16, 30, tzinfo=timezone.utc))
    assert len(urls) == 1
    assert out["data_quality"]["missing_recent_dates"] == []


def test_filled_close_is_dividend_adjusted(monkeypatch):
    def add_adjclose(res):
        closes = res["indicators"]["quote"][0]["close"]
        adj = [None if c is None else c * 0.98 for c in closes[:-1]] + [closes[-1]]
        res["indicators"]["adjclose"] = [{"adjclose": adj}]

    out, _ = run_gaps(monkeypatch, gap_candles(), edit=add_adjclose)
    assert out["last_30_closes"][-2] == round(130.615 * 0.98, 2)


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


def test_exchange_rank_us_isin():
    isin = "US0378331005"
    assert analyze._exchange_rank("AAPL", isin) == 0           # US listing (no dot) first
    assert analyze._exchange_rank("APC.DE", isin) == 10        # Xetra after the US listing
    assert analyze._exchange_rank("MC.PA", isin) == 12
    assert analyze._exchange_rank("SAN.F", isin) == 30         # Frankfurt below the majors
    assert analyze._exchange_rank("SAN.MU", isin) == 31        # regionals below Frankfurt
    assert analyze._exchange_rank("AAPL.MX", isin) == 32       # unknown suffix is NOT a US listing
    assert analyze._exchange_rank("RNMBY", isin, "OTC") == 99  # OTC last
    assert analyze._exchange_rank("RNMBY", isin, "PNK") == 99  # raw OTC exchange code


def test_exchange_rank_european_isin():
    isin = "IE00B4L5Y983"
    assert analyze._exchange_rank("EUNL.DE", isin) == 0        # Xetra first
    assert analyze._exchange_rank("IWDA.L", isin) == 11
    assert analyze._exchange_rank("MC.PA", isin) == 12
    assert analyze._exchange_rank("EUNL", isin) == 30          # US listing after the majors
    assert analyze._exchange_rank("SAN.F", isin) == 32         # Frankfurt below the majors
    assert analyze._exchange_rank("SAN.MU", isin) == 33        # regionals below Frankfurt
    assert analyze._exchange_rank("RNMBY", isin, "OTC") == 99


def test_exchange_rank_european_home_exchanges_beat_frankfurt():
    # Every major European home exchange ranks above Frankfurt (.F) for
    # European ISINs, not just .DE/.L/.PA/.AS/.MI/.SW.
    se = "SE0000108656"  # Ericsson
    assert analyze._exchange_rank("ERIC-B.ST", se) < analyze._exchange_rank("ERCB.F", se)
    es = "ES0134960018"  # Inditex
    assert analyze._exchange_rank("ITX.MC", es) < analyze._exchange_rank("IXD1.F", es)
    cz = "CZ0005112300"  # ČEZ
    assert analyze._exchange_rank("CEZ.PR", cz) < analyze._exchange_rank("CEZ.F", cz)
    pl = "PLPKO0000016"  # PKO Bank Polski
    assert analyze._exchange_rank("PKO.WA", pl) < analyze._exchange_rank("PKO.F", pl)
    # Safety net: even an unknown suffix ranks above Frankfurt for European ISINs
    assert analyze._exchange_rank("XYZ.XX", "IE00B4L5Y983") < analyze._exchange_rank("XYZ.F", "IE00B4L5Y983")


def test_european_isin_prefixes_complete():
    for prefix in ["PL", "CZ", "HU", "HR", "RO", "BG", "CY", "JE", "GG", "IM"]:
        assert prefix in analyze.EUROPEAN_ISIN_PREFIXES, prefix
    # CH (Switzerland) deliberately stays outside: home exchange SIX via HOME_EXCHANGE_SUFFIXES
    assert "CH" not in analyze.EUROPEAN_ISIN_PREFIXES


def test_exchange_rank_home_exchange_isin():
    # Canadian ISIN (Shopify): Toronto first, then the US listing, Frankfurt last
    isin = "CA82509L1076"
    assert analyze._exchange_rank("SHOP.TO", isin) == 0
    assert analyze._exchange_rank("SHOP", isin) == 10
    assert analyze._exchange_rank("SHOP.DE", isin) == 20
    assert analyze._exchange_rank("307.F", isin) == 40
    # Swiss, Japanese and Australian ISINs prefer their home exchange
    assert analyze._exchange_rank("NESN.SW", "CH0038863350") == 0
    assert analyze._exchange_rank("7203.T", "JP3633400001") == 0
    assert analyze._exchange_rank("BHP.AX", "AU000000BHP4") == 0


def test_isin_check_digit():
    assert analyze._isin_check_digit_ok("IE00B4L5Y983")
    assert analyze._isin_check_digit_ok("US0378331005")
    assert analyze._isin_check_digit_ok("CA82509L1076")
    assert not analyze._isin_check_digit_ok("IE00B4L5Y984")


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


# ---------- Review regression tests: ISIN resolution edge cases ----------

def test_search_non_european_isin_prefers_home_exchange(monkeypatch):
    """Canadian ISIN: Toronto listing beats Frankfurt, no retry needed."""
    calls = []

    def fake_fetch(url):
        calls.append(url)
        return make_search_payload([
            quote("307.F", "Shopify Inc.", exch_disp="Frankfurt", quote_type="EQUITY"),
            quote("SHOP", "Shopify Inc.", exch_disp="NASDAQ", quote_type="EQUITY"),
            quote("SHOP.TO", "Shopify Inc.", exch_disp="TSX", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("CA82509L1076")
    assert results[0]["symbol"] == "SHOP.TO"  # home exchange first
    assert results[-1]["symbol"] == "307.F"  # Frankfurt last
    assert len(calls) == 1  # preferred listing found, no retry


def test_search_non_european_isin_retry_finds_home_exchange(monkeypatch):
    """Canadian ISIN with only a Frankfurt hit: retry finds the Toronto listing."""
    def fake_fetch(url):
        if "CA82509L1076" in url:
            return make_search_payload([
                quote("307.F", "Shopify Inc.", exch_disp="Frankfurt", quote_type="EQUITY"),
            ])
        return make_search_payload([
            quote("307.F", "Shopify Inc.", exch_disp="Frankfurt", quote_type="EQUITY"),
            quote("SHOP.TO", "Shopify Inc.", exch_disp="TSX", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("CA82509L1076")
    assert results[0]["symbol"] == "SHOP.TO"


def test_search_us_isin_unknown_suffix_is_not_us_listing(monkeypatch):
    """AAPL.MX must not count as the US listing and must not stop the retry."""
    calls = []

    def fake_fetch(url):
        calls.append(url)
        if "US0378331005" in url:
            return make_search_payload([
                quote("AAPL.MX", "Apple Inc.", exch_disp="BMV", quote_type="EQUITY"),
                quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
            ])
        return make_search_payload([
            quote("AAPL.MX", "Apple Inc.", exch_disp="BMV", quote_type="EQUITY"),
            quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
            quote("AAPL", "Apple Inc.", exch_disp="NASDAQ", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("US0378331005")
    assert len(calls) == 2  # retry happened despite AAPL.MX
    assert results[0]["symbol"] == "AAPL"  # real US listing wins


def test_search_us_isin_unknown_suffix_not_promoted(monkeypatch):
    """Without a real US listing, APC.DE beats AAPL.MX (no pesos analysis)."""
    def fake_fetch(url):
        return make_search_payload([
            quote("AAPL.MX", "Apple Inc.", exch_disp="BMV", quote_type="EQUITY"),
            quote("APC.DE", "Apple Inc.", exch_disp="Xetra", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("US0378331005")
    assert results[0]["symbol"] == "APC.DE"


def test_retry_skips_empty_names(monkeypatch):
    """A nameless .DE hit must not be accepted by the name-match retry."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        return make_search_payload([
            quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            quote("NAMELESS.DE", None, exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    assert [r["symbol"] for r in results] == ["IWDA.L"]  # nameless hit not added


def test_retry_requires_exact_name_match(monkeypatch):
    """Sister share classes with overlapping names must be rejected."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        return make_search_payload([
            quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            quote("HEDGED.DE", "iShares Core MSCI World UCITS ETF Hedged", exch_disp="Xetra"),
            quote("ACC.DE", "iShares Core MSCI World UCITS ETF Acc", exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    # Fallback to the original hits when no exact name match exists
    assert [r["symbol"] for r in results] == ["IWDA.L"]


def test_retry_rejects_similar_but_different_name(monkeypatch):
    """A short name like 'Apple' must not match 'Apple Hospitality REIT'."""
    def fake_fetch(url):
        if "US0378331005" in url:
            return make_search_payload([
                quote("APC.DE", "Apple", exch_disp="Xetra", quote_type="EQUITY"),
            ])
        return make_search_payload([
            quote("APC.DE", "Apple", exch_disp="Xetra", quote_type="EQUITY"),
            quote("APHC", "Apple Hospitality REIT", exch_disp="NYSE", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("US0378331005")
    assert [r["symbol"] for r in results] == ["APC.DE"]


def test_retry_without_name_does_not_retry(monkeypatch):
    """If the first hit has no name, no retry is made."""
    calls = []

    def fake_fetch(url):
        calls.append(url)
        return make_search_payload([
            quote("IWDA.L", None, exch_disp="LSE"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    assert len(calls) == 1
    assert results[0]["symbol"] == "IWDA.L"


def test_lowercase_and_padded_isin_accepted(monkeypatch):
    def fake_fetch(url):
        return make_search_payload([
            quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            quote("EUNL.DE", "iShares Core MSCI World UCITS ETF", exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search(" ie00b4l5y983 ")
    assert results[0]["symbol"] == "EUNL.DE"  # sorted as ISIN, not as name
    out = analyze.resolve_isin("ie00b4l5y983")
    assert out["isin"] == "IE00B4L5Y983"
    assert out["symbol"] == "EUNL.DE"


def test_isin_invalid_check_digit_rejected():
    out = analyze.resolve_isin("IE00B4L5Y984")  # last digit changed
    assert "error" in out
    assert "Invalid ISIN" in out["error"]


def test_retry_network_error_keeps_first_results(monkeypatch):
    """A failing retry must not break the resolve; keep the first results."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        raise urllib.error.URLError("boom")

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    assert [r["symbol"] for r in results] == ["IWDA.L"]


# ---------- Second review round: European home exchanges, OTC codes, flags ----------

def test_is_otc_exchange_codes():
    assert analyze._is_otc_exchange("OTC")
    assert analyze._is_otc_exchange("OTC Markets")
    assert analyze._is_otc_exchange("PNK")  # raw Yahoo code for OTC Markets
    assert analyze._is_otc_exchange("pnk")
    assert not analyze._is_otc_exchange("NASDAQ")
    assert not analyze._is_otc_exchange("XETRA")
    assert not analyze._is_otc_exchange(None)


def test_search_otc_code_beats_frankfurt_not(monkeypatch):
    """RNMBY with raw exchange code PNK is OTC and must not beat RHM.F."""
    def fake_fetch(url):
        return make_search_payload([
            quote("RNMBY", "Rheinmetall AG (OTC)", exch_disp="PNK", quote_type="EQUITY"),
            quote("RHM.F", "Rheinmetall AG", exch_disp="Frankfurt", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("DE0007030033")  # Rheinmetall ISIN
    assert results[0]["symbol"] == "RHM.F"
    assert results[-1]["symbol"] == "RNMBY"


def test_search_european_isin_home_exchange_beats_frankfurt(monkeypatch):
    """Ericsson (SE): Stockholm listing beats Frankfurt."""
    def fake_fetch(url):
        return make_search_payload([
            quote("ERCB.F", "Telefonaktiebolaget LM Ericsson", exch_disp="Frankfurt", quote_type="EQUITY"),
            quote("ERIC-B.ST", "Telefonaktiebolaget LM Ericsson", exch_disp="Stockholm", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("SE0000108656")
    assert results[0]["symbol"] == "ERIC-B.ST"
    assert results[-1]["symbol"] == "ERCB.F"


def test_search_european_isin_retry_finds_home_exchange(monkeypatch):
    """Only a Frankfurt hit: the retry finds the Stockholm listing (not just .DE)."""
    def fake_fetch(url):
        if "SE0000108656" in url:
            return make_search_payload([
                quote("ERCB.F", "Telefonaktiebolaget LM Ericsson", exch_disp="Frankfurt", quote_type="EQUITY"),
            ])
        return make_search_payload([
            quote("ERCB.F", "Telefonaktiebolaget LM Ericsson", exch_disp="Frankfurt", quote_type="EQUITY"),
            quote("ERIC-B.ST", "Telefonaktiebolaget LM Ericsson", exch_disp="Stockholm", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("SE0000108656")
    assert results[0]["symbol"] == "ERIC-B.ST"


def test_search_cz_pl_home_exchange_beats_frankfurt(monkeypatch):
    """ČEZ (CZ) and PKO (PL): Prague/Warsaw listings beat Frankfurt."""
    def fake_fetch(url):
        if "CZ0005112300" in url:
            return make_search_payload([
                quote("CEZ.F", "ČEZ, a. s.", exch_disp="Frankfurt", quote_type="EQUITY"),
                quote("CEZ.PR", "ČEZ, a. s.", exch_disp="Prague", quote_type="EQUITY"),
            ])
        return make_search_payload([
            quote("PKO.F", "P KO Bank Polski", exch_disp="Frankfurt", quote_type="EQUITY"),
            quote("PKO.WA", "P KO Bank Polski", exch_disp="Warsaw", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    assert analyze.search("CZ0005112300")[0]["symbol"] == "CEZ.PR"
    assert analyze.search("PLPKO0000016")[0]["symbol"] == "PKO.WA"


def test_resolve_matched_by_name_flag(monkeypatch):
    """matched_by_name tells apart ISIN-direct hits from name-retry hits."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        return make_search_payload([
            quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            quote("EUNL.DE", "iShares Core MSCI World UCITS ETF", exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    out = analyze.resolve_isin("IE00B4L5Y983")
    assert out["symbol"] == "EUNL.DE"
    assert out["matched_by_name"] is True  # found via the name retry

    def fake_fetch_direct(url):
        return make_search_payload([
            quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            quote("EUNL.DE", "iShares Core MSCI World UCITS ETF", exch_disp="Xetra"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch_direct)
    out = analyze.resolve_isin("IE00B4L5Y983")
    assert out["symbol"] == "EUNL.DE"
    assert out["matched_by_name"] is False  # found directly by ISIN


def test_retry_timeout_keeps_first_results(monkeypatch):
    """A read timeout during the retry must not break the resolve."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        raise TimeoutError("timed out")

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    assert [r["symbol"] for r in results] == ["IWDA.L"]


def test_retry_broken_json_keeps_first_results(monkeypatch):
    """A broken JSON response during the retry must not break the resolve."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        raise json.JSONDecodeError("Expecting value", "doc", 0)

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("IE00B4L5Y983")
    assert [r["symbol"] for r in results] == ["IWDA.L"]


# ---------- Third review round: matched_by_name provenance, European home rank ----------

def test_matched_by_name_false_when_isin_hit_wins(monkeypatch):
    """Retry adds a listing that does not win: the flag stays False."""
    def fake_fetch(url):
        if "IE00B4L5Y983" in url:
            return make_search_payload([
                quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            ])
        return make_search_payload([
            quote("IWDA.L", "iShares Core MSCI World UCITS ETF", exch_disp="LSE"),
            quote("IWDA.AS", "iShares Core MSCI World UCITS ETF", exch_disp="Euronext Amsterdam"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    out = analyze.resolve_isin("IE00B4L5Y983")
    assert out["symbol"] == "IWDA.L"  # ISIN hit ranks above the retry hit
    assert out["matched_by_name"] is False
    assert all("_via_name" not in c for c in out["candidates"])  # no marker leak


def test_european_home_exchange_ranks_after_xetra():
    # SE: the home exchange .ST ranks right after .DE, before other majors like .L
    se = "SE0000108656"
    assert analyze._exchange_rank("ERIC-B.ST", se) == 1
    assert analyze._exchange_rank("ERIC-B.ST", se) < analyze._exchange_rank("0O87.L", se)
    # ES: home .MC before .MI
    es = "ES0134960018"
    assert analyze._exchange_rank("ITX.MC", es) < analyze._exchange_rank("ITX.MI", es)
    # IE and LU are fund domiciles: no home entry, fixed major order is kept
    assert "IE" not in analyze.EUROPEAN_HOME_SUFFIXES
    assert "LU" not in analyze.EUROPEAN_HOME_SUFFIXES
    ie = "IE00B4L5Y983"
    assert analyze._exchange_rank("FUND.L", ie) < analyze._exchange_rank("FUND.IR", ie)


def test_search_european_isin_home_beats_secondary_listing(monkeypatch):
    """Ericsson (SE): Stockholm beats the thinly traded London line."""
    def fake_fetch(url):
        return make_search_payload([
            quote("0O87.L", "Telefonaktiebolaget LM Ericsson", exch_disp="London", quote_type="EQUITY"),
            quote("ERIC-B.ST", "Telefonaktiebolaget LM Ericsson", exch_disp="Stockholm", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    results = analyze.search("SE0000108656")
    assert results[0]["symbol"] == "ERIC-B.ST"


# ---------- Fourth round: IE/LU companies vs funds, smaller-country homes ----------

def test_ie_company_gets_home_exchange_lu_keeps_fixed_order():
    # Kerry Group (IE company): Dublin .IR right after .DE, before London .L
    ie = "IE1234567891"
    assert analyze._exchange_rank("KRZ.IR", ie, "", "EQUITY") == 1
    assert analyze._exchange_rank("KRZ.IR", ie, "", "EQUITY") < analyze._exchange_rank("KYGA.L", ie, "", "EQUITY")
    # LU companies keep the fixed major-exchange order (no home rule):
    # Paris .PA beats Amsterdam .AS and the thin Luxembourg venue .LU
    lu = "LU1234567896"
    assert analyze._exchange_rank("MT.PA", lu, "", "EQUITY") < analyze._exchange_rank("MT.AS", lu, "", "EQUITY")
    assert analyze._exchange_rank("SESG.PA", lu, "", "EQUITY") < analyze._exchange_rank("SESGL.LU", lu, "", "EQUITY")
    # Funds from IE/LU keep the fixed major-exchange order
    assert analyze._exchange_rank("FUND.L", ie, "", "ETF") < analyze._exchange_rank("FUND.IR", ie, "", "ETF")
    assert analyze._exchange_rank("FUND.PA", lu, "", "ETF") < analyze._exchange_rank("FUND.AS", lu, "", "ETF")


def test_search_ie_company_prefers_dublin(monkeypatch):
    """Kerry Group (IE, EQUITY): Dublin beats London."""
    def fake_fetch(url):
        return make_search_payload([
            quote("KYGA.L", "Kerry Group plc", exch_disp="London", quote_type="EQUITY"),
            quote("KRZ.IR", "Kerry Group plc", exch_disp="Dublin", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    assert analyze.search("IE1234567891")[0]["symbol"] == "KRZ.IR"


def test_search_lu_company_keeps_fixed_order(monkeypatch):
    """SES (LU, EQUITY): fixed order - Paris beats the thin Luxembourg venue."""
    def fake_fetch(url):
        return make_search_payload([
            quote("SESGL.LU", "SES S.A.", exch_disp="Luxembourg", quote_type="EQUITY"),
            quote("SESG.PA", "SES S.A.", exch_disp="Paris", quote_type="EQUITY"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    assert analyze.search("LU0088087324")[0]["symbol"] == "SESG.PA"


def test_search_ie_fund_keeps_fixed_order(monkeypatch):
    """IE fund (ETF): fixed major order, London beats Dublin."""
    def fake_fetch(url):
        return make_search_payload([
            quote("FUND.IR", "Some IE UCITS ETF", exch_disp="Dublin", quote_type="ETF"),
            quote("FUND.L", "Some IE UCITS ETF", exch_disp="London", quote_type="ETF"),
        ])

    monkeypatch.setattr(analyze, "fetch_json", fake_fetch)
    assert analyze.search("IE00B4L5Y983")[0]["symbol"] == "FUND.L"


def test_smaller_country_home_exchanges():
    # Confirmed Yahoo suffixes: Estonia .TL (Tallink TAL1T.TL), Romania .RO (OMV
    # Petrom SNP.RO), Lithuania .VS (Ignitis IGN1L.VS, exchange code "LIT")
    ee = "EE1234567895"
    assert analyze._exchange_rank("TAL1T.TL", ee) == 1
    assert analyze._exchange_rank("TAL1T.TL", ee) < analyze._exchange_rank("TAL1T.L", ee)
    ro = "RO1234567898"
    assert analyze._exchange_rank("SNP.RO", ro) == 1
    assert analyze._exchange_rank("SNP.RO", ro) < analyze._exchange_rank("SNP.L", ro)
    lt = "LT1234567899"
    assert analyze._exchange_rank("IGN1L.VS", lt) == 1
    assert analyze._exchange_rank("IGN1L.VS", lt) < analyze._exchange_rank("IGN1L.L", lt)



