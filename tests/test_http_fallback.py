"""Testy vrstvenej stratégie stahovania (httpx -> curl_cffi pri Cloudflare)."""

import pytest

from ff_agent import ff_client
from ff_agent.ff_client import ForexFactoryError


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    """Cache aj zapamataná strategia by tieto testy zamaskovali."""
    monkeypatch.setattr(ff_client.cache, "get", lambda key: None)
    monkeypatch.setattr(ff_client.cache, "set", lambda key, payload: None)
    monkeypatch.setattr(ff_client, "_WORKING_STRATEGY", {})


def test_httpx_success_skips_fallback(monkeypatch):
    calls = []
    monkeypatch.setattr(ff_client, "curl_requests", object())
    monkeypatch.setattr(
        ff_client, "_fetch_httpx", lambda url, h: calls.append("httpx") or "obsah"
    )
    monkeypatch.setattr(
        ff_client, "_fetch_curl_cffi", lambda url, h: calls.append("curl") or "obsah"
    )

    assert ff_client._http_get("https://x.test") == "obsah"
    assert calls == ["httpx"], "curl_cffi sa nema volat, ked httpx uspeje"


def test_falls_back_to_curl_on_403(monkeypatch):
    calls = []

    def failing_httpx(url, headers):
        calls.append("httpx")
        raise ForexFactoryError("Client error '403 Forbidden'")

    monkeypatch.setattr(ff_client, "curl_requests", object())
    monkeypatch.setattr(ff_client, "_fetch_httpx", failing_httpx)
    monkeypatch.setattr(
        ff_client, "_fetch_curl_cffi", lambda url, h: calls.append("curl") or "<html>"
    )

    assert ff_client._http_get("https://x.test") == "<html>"
    assert calls == ["httpx", "curl"]


def test_ajax_headers_used_for_detail_endpoint(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        ff_client,
        "_fetch_httpx",
        lambda url, headers: seen.update(headers) or "{}",
    )
    monkeypatch.setattr(ff_client, "curl_requests", None)

    ff_client._http_get("https://x.test", ajax=True)
    assert seen.get("X-Requested-With") == "XMLHttpRequest"
    assert seen.get("Sec-Fetch-Mode") == "cors"


def test_browser_headers_used_for_html(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        ff_client,
        "_fetch_httpx",
        lambda url, headers: seen.update(headers) or "<html>",
    )
    monkeypatch.setattr(ff_client, "curl_requests", None)

    ff_client._http_get("https://x.test", ajax=False)
    assert "X-Requested-With" not in seen, "HTML stranka by vratila len fragment"
    assert seen.get("Sec-Fetch-Mode") == "navigate"


def test_error_mentions_curl_cffi_hint_when_missing(monkeypatch):
    monkeypatch.setattr(ff_client, "curl_requests", None)

    def failing(url, headers):
        raise ForexFactoryError("Client error '403 Forbidden'")

    monkeypatch.setattr(ff_client, "_fetch_httpx", failing)

    with pytest.raises(ForexFactoryError) as excinfo:
        ff_client._http_get("https://x.test")
    assert "curl_cffi" in str(excinfo.value)


def test_working_strategy_is_remembered_per_host(monkeypatch):
    """Po prvom 403 uz nema zmysel skusat httpx na tom istom hoste znova."""
    calls = []

    def failing_httpx(url, headers):
        calls.append("httpx")
        raise ForexFactoryError("Client error '403 Forbidden'")

    monkeypatch.setattr(ff_client, "curl_requests", object())
    monkeypatch.setattr(ff_client, "_fetch_httpx", failing_httpx)
    monkeypatch.setattr(
        ff_client, "_fetch_curl_cffi", lambda url, h: calls.append("curl") or "<html>"
    )

    ff_client._http_get("https://www.forexfactory.com/calendar")
    assert calls == ["httpx", "curl"]

    calls.clear()
    ff_client._http_get("https://www.forexfactory.com/calendar/details/0-1")
    assert calls == ["curl"], "druhy request uz ma ist rovno cez curl_cffi"


def test_other_host_still_tries_httpx_first(monkeypatch):
    """Zapamatanie je per-host: feed nie je za Cloudflare a ma ostat na httpx."""
    calls = []
    monkeypatch.setattr(ff_client, "curl_requests", object())
    monkeypatch.setattr(
        ff_client,
        "_fetch_httpx",
        lambda url, h: (calls.append(url), "ok")[1]
        if "faireconomy" in url
        else (_ for _ in ()).throw(ForexFactoryError("403 Forbidden")),
    )
    monkeypatch.setattr(ff_client, "_fetch_curl_cffi", lambda url, h: "<html>")

    ff_client._http_get("https://www.forexfactory.com/calendar")  # naucí sa curl
    ff_client._http_get("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
    assert calls == ["https://nfs.faireconomy.media/ff_calendar_thisweek.json"]


def test_forgets_strategy_when_it_stops_working(monkeypatch):
    monkeypatch.setattr(ff_client, "curl_requests", object())
    monkeypatch.setattr(ff_client, "_WORKING_STRATEGY", {"x.test": "curl_cffi"})

    def failing(url, headers):
        raise ForexFactoryError("timeout")

    monkeypatch.setattr(ff_client, "_fetch_httpx", failing)
    monkeypatch.setattr(ff_client, "_fetch_curl_cffi", failing)

    with pytest.raises(ForexFactoryError):
        ff_client._http_get("https://x.test/a")
    assert "x.test" not in ff_client._WORKING_STRATEGY


def test_all_strategies_failed_reports_both(monkeypatch):
    monkeypatch.setattr(ff_client, "curl_requests", object())

    def failing(url, headers):
        raise ForexFactoryError("timeout")

    monkeypatch.setattr(ff_client, "_fetch_httpx", failing)
    monkeypatch.setattr(ff_client, "_fetch_curl_cffi", failing)

    with pytest.raises(ForexFactoryError) as excinfo:
        ff_client._http_get("https://x.test")
    message = str(excinfo.value)
    assert "httpx" in message and "curl_cffi" in message
