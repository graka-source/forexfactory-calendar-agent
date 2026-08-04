"""Diagnostika pristupu na ForexFactory.

Otestuje vsetky tri datove zdroje kazdou dostupnou strategiou a vypise,
co presne funguje. Pouzitie::

    python scripts/diagnose_ff.py
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ff_agent.config import AJAX_HEADERS, BROWSER_HEADERS, FF_BASE_URL  # noqa: E402
from ff_agent import ff_client  # noqa: E402

OK = "OK  "
FAIL = "CHYBA"


def _week_url() -> str:
    today = ff_client.today_ff()
    start = today - timedelta(days=(today.weekday() + 1) % 7)
    return ff_client._ff_url_for(start, start + timedelta(days=6))


def probe(label: str, fn) -> bool:
    try:
        result = fn()
    except Exception as exc:  # noqa: BLE001 - diagnostika chce vidiet vsetko
        message = str(exc).replace("\n", " ")
        print(f"  [{FAIL}] {label}\n           {message[:160]}")
        return False
    print(f"  [{OK}] {label} -> {result}")
    return True


def check_version() -> bool:
    """Overi, ze bezi aktualna verzia datovej vrstvy (nie stary skopirovany subor)."""
    missing = [
        name
        for name in ("curl_requests", "_fetch_httpx", "_fetch_curl_cffi")
        if not hasattr(ff_client, name)
    ]
    if not missing:
        return True
    print("\n" + "!" * 72)
    print("ZASTARANY src/ff_agent/ff_client.py")
    print("!" * 72)
    print(f"Chybaju: {', '.join(missing)}")
    print("\nMas novy diagnosticky skript, ale staru datovu vrstvu.")
    print("Skopiruj znova tieto subory:")
    print("   src/ff_agent/ff_client.py")
    print("   src/ff_agent/config.py")
    print("   requirements.txt")
    print("   pyproject.toml")
    print(f"\nPouzity ff_client.py: {ff_client.__file__}")
    return False


def main() -> int:
    print("=" * 72)
    print("DIAGNOSTIKA PRISTUPU NA FOREXFACTORY")
    print("=" * 72)

    if not check_version():
        return 3

    has_curl = ff_client.curl_requests is not None
    print(f"\ncurl_cffi nainstalovane: {'ano' if has_curl else 'NIE'}")
    if not has_curl:
        print("  (bez neho nemame fallback na obchadzku Cloudflare)")

    week_url = _week_url()
    print(f"\nTestovana URL kalendara: {week_url}")

    # -- 1. JSON feed -------------------------------------------------------
    print("\n[1] JSON feed (nazvy, casy, impact - 'cervene' udalosti)")
    feed_ok = probe(
        "faireconomy ff_calendar_thisweek.json",
        lambda: f"{len(ff_client.fetch_feed('thisweek'))} udalosti",
    )

    # -- 2. HTML kalendar (event_id) ---------------------------------------
    print("\n[2] HTML kalendar (potrebny pre event_id -> 'open detail')")
    probe(
        "httpx + browser hlavicky",
        lambda: f"{len(ff_client._fetch_httpx(week_url, BROWSER_HEADERS))} znakov",
    )
    if has_curl:
        probe(
            "curl_cffi (impersonate Chrome)",
            lambda: f"{len(ff_client._fetch_curl_cffi(week_url, BROWSER_HEADERS))} znakov",
        )

    ids: list[int] = []
    try:
        events = ff_client.fetch_calendar_html(
            ff_client.today_ff(), ff_client.today_ff() + timedelta(days=6)
        )
        ids = [e.event_id for e in events if e.event_id]
        print(f"  [{OK if ids else FAIL}] parsovanie -> {len(events)} udalosti, "
              f"{len(ids)} s event_id")
    except Exception as exc:  # noqa: BLE001
        print(f"  [{FAIL}] parsovanie -> {str(exc)[:160]}")

    # -- 3. Detail endpoint -------------------------------------------------
    print("\n[3] Detail endpoint ('open detail')")
    detail_url = f"{FF_BASE_URL}/calendar/details/0-{ids[0] if ids else 141585}"
    print(f"  URL: {detail_url}")
    probe(
        "httpx + ajax hlavicky",
        lambda: f"{len(ff_client._fetch_httpx(detail_url, AJAX_HEADERS))} znakov",
    )
    if has_curl:
        probe(
            "curl_cffi + ajax hlavicky",
            lambda: f"{len(ff_client._fetch_curl_cffi(detail_url, AJAX_HEADERS))} znakov",
        )

    detail_ok = False
    if ids:
        detail_ok = probe(
            "kompletne nacitanie detailu",
            lambda: f"{len(ff_client.fetch_event_detail(ids[0]).specs)} poloziek",
        )

    # -- Zaver --------------------------------------------------------------
    print("\n" + "=" * 72)
    print("ZAVER")
    print("=" * 72)
    if feed_ok and ids and detail_ok:
        print("Vsetko funguje - agent zvladne aj zoznam udalosti aj detaily.")
        return 0
    if feed_ok and not ids:
        print("Funguje LEN feed. Agent vypise udalosti vratane cervenych,")
        print("ale nevie otvorit 'open detail' (chyba event_id z HTML).")
        if not has_curl:
            print("\nSkus: pip install curl_cffi   a spusti diagnostiku znova.")
        else:
            print("\ncurl_cffi uz mas - posli mi vystup tejto diagnostiky.")
        return 1
    if not feed_ok:
        print("Nefunguje ani feed - skontroluj internet / firewall / proxy.")
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
