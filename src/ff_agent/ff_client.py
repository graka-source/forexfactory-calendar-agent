"""Datova vrstva - ziskavanie a parsovanie kalendara z ForexFactory.

Pouzivame tri zdroje, zoradene podla spolahlivosti:

1. **JSON feed** (``nfs.faireconomy.media/ff_calendar_thisweek.json``)
   Oficialny verejny feed prevadzkovany majitelom ForexFactory. Obsahuje
   absolutny cas s offsetom a pole ``impact`` (High/Medium/Low/Holiday),
   ktore priamo zodpoveda farbe ikonky na webe. Nema vsak ``event_id``.

2. **HTML stranka kalendara** (``forexfactory.com/calendar?week=...``)
   Jediny zdroj, ktory nesie ``event_id``. Stranka ma data v JS premennej
   ``window.calendarComponentStates`` - preferujeme ju; ak sa zmeni,
   padame na klasicky parsing ``<tr class="calendar__row">``.

3. **Detail endpoint** (``forexfactory.com/calendar/details/0-<id>``)
   Presne to, co web zobrazi po kliknuti na "open detail": Source, Measures,
   Usual Effect, Frequency, Next Release, FF Notes, Why Traders Care, ...

Zdroje sa spajaju: casy a impact z feedu, ``event_id`` z HTML.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

try:  # volitelna zavislost - obchadza fingerprintovanie Cloudflare
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover
    curl_requests = None

from .cache import cache
from .config import (
    AJAX_HEADERS,
    BROWSER_HEADERS,
    CURL_IMPERSONATE,
    FF_CALENDAR_URL,
    FF_DETAIL_URL,
    FF_JSON_FEED,
    FF_TIMEZONE,
    HTTP_TIMEOUT,
    USER_TIMEZONE,
)
from .models import CalendarEvent, EventDetail, EventSpec, HistoryPoint, Impact

log = logging.getLogger(__name__)

FF_TZ = ZoneInfo(FF_TIMEZONE)
USER_TZ = ZoneInfo(USER_TIMEZONE)

#: Lazy inicializovana curl_cffi session (drzi Cloudflare cookies).
_CURL_SESSION = None

#: Ktora strategia naposledy fungovala na danom hoste ({"host": "curl_cffi"}).
#: forexfactory.com je za Cloudflare a httpx tam zlyha vzdy - nema zmysel
#: to skusat pri kazdom requeste odznova.
_WORKING_STRATEGY: dict[str, str] = {}

_MONTHS = [
    "jan", "feb", "mar", "apr", "may", "jun",
    "jul", "aug", "sep", "oct", "nov", "dec",
]


class ForexFactoryError(RuntimeError):
    """Chyba pri komunikacii s ForexFactory."""


# ---------------------------------------------------------------------------
# Pomocne funkcie pre obdobia
# ---------------------------------------------------------------------------

def today_ff() -> date:
    """Dnesny den v casovej zone, v ktorej ForexFactory publikuje kalendar."""
    return datetime.now(FF_TZ).date()


def resolve_period(period: str, reference: Optional[date] = None) -> tuple[date, date, str]:
    """Prelozi textove obdobie na (od, do, popis).

    Podporovane: ``today``, ``tomorrow``, ``yesterday``, ``this_week``,
    ``next_week``, ``last_week``, ``next_7_days``, alebo konkretny datum
    ``YYYY-MM-DD``, pripadne rozsah ``YYYY-MM-DD..YYYY-MM-DD``.
    """
    ref = reference or today_ff()
    key = (period or "this_week").strip().lower().replace("-", "_").replace(" ", "_")

    # ForexFactory tyzden zacina v nedelu.
    week_start = ref - timedelta(days=(ref.weekday() + 1) % 7)

    table = {
        "today": (ref, ref, "dnes"),
        "tomorrow": (ref + timedelta(days=1), ref + timedelta(days=1), "zajtra"),
        "yesterday": (ref - timedelta(days=1), ref - timedelta(days=1), "vcera"),
        "this_week": (week_start, week_start + timedelta(days=6), "tento tyzden"),
        "next_week": (
            week_start + timedelta(days=7),
            week_start + timedelta(days=13),
            "buduci tyzden",
        ),
        "last_week": (
            week_start - timedelta(days=7),
            week_start - timedelta(days=1),
            "minuly tyzden",
        ),
        "next_7_days": (ref, ref + timedelta(days=7), "najblizsich 7 dni"),
    }
    if key in table:
        return table[key]

    if ".." in key:
        raw_start, raw_end = key.split("..", 1)
        return (
            date.fromisoformat(raw_start.replace("_", "-")),
            date.fromisoformat(raw_end.replace("_", "-")),
            f"{raw_start} - {raw_end}",
        )

    try:
        exact = date.fromisoformat(period.strip())
    except ValueError as exc:  # pragma: no cover - obranny kod
        raise ValueError(
            f"Neznamy format obdobia: {period!r}. Pouzi today/tomorrow/this_week/"
            f"next_week/last_week alebo datum YYYY-MM-DD."
        ) from exc
    return exact, exact, exact.isoformat()


def _feed_scopes_for(start: date, end: date, reference: Optional[date] = None) -> list[str]:
    """Ktore tyzdenne feedy treba stiahnut, aby pokryli interval."""
    ref = reference or today_ff()
    this_start = ref - timedelta(days=(ref.weekday() + 1) % 7)
    scopes: list[str] = []
    mapping = {
        -1: "lastweek",
        0: "thisweek",
        1: "nextweek",
    }
    cursor = start
    while cursor <= end:
        cur_week = cursor - timedelta(days=(cursor.weekday() + 1) % 7)
        offset = round((cur_week - this_start).days / 7)
        scope = mapping.get(offset)
        if scope and scope not in scopes:
            scopes.append(scope)
        cursor += timedelta(days=1)
    return scopes or ["thisweek"]


def _ff_url_for(start: date, end: date) -> str:
    """URL HTML kalendara, ktora pokryje dany interval (den alebo tyzden)."""
    if start == end:
        return f"{FF_CALENDAR_URL}?day={_MONTHS[start.month - 1]}{start.day}.{start.year}"
    week_start = start - timedelta(days=(start.weekday() + 1) % 7)
    return (
        f"{FF_CALENDAR_URL}?week="
        f"{_MONTHS[week_start.month - 1]}{week_start.day}.{week_start.year}"
    )


def _norm(text: str) -> str:
    """Normalizacia nazvu udalosti pre parovanie medzi zdrojmi."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _fetch_httpx(url: str, headers: dict) -> str:
    """Standardny GET cez httpx."""
    try:
        with httpx.Client(
            headers=headers, timeout=HTTP_TIMEOUT, follow_redirects=True
        ) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.text
    except httpx.HTTPError as exc:
        raise ForexFactoryError(str(exc)) from exc


def _fetch_curl_cffi(url: str, headers: dict) -> str:
    """GET s napodobnenim TLS/JA3 fingerprintu realneho Chromu.

    ForexFactory je za Cloudflare, ktory blokuje nielen podla hlaviciek, ale aj
    podla TLS handshake-u. ``httpx`` (OpenSSL) ma iny fingerprint ako prehliadac
    a dostane 403; ``curl_cffi`` sa vie zatvarit ako Chrome.
    """
    if curl_requests is None:
        raise ForexFactoryError(
            "curl_cffi nie je nainstalovane (pip install curl_cffi)"
        )
    session = _curl_session()
    try:
        response = session.get(url, headers=headers, timeout=HTTP_TIMEOUT)
    except Exception as exc:  # curl_cffi ma vlastnu hierarchiu vynimiek
        raise ForexFactoryError(str(exc)) from exc
    if response.status_code >= 400:
        raise ForexFactoryError(f"HTTP {response.status_code}")
    return response.text


def _curl_session():
    """Jedna zdielana session - drzi si Cloudflare cookies medzi requestami."""
    global _CURL_SESSION
    if _CURL_SESSION is None:
        _CURL_SESSION = curl_requests.Session(impersonate=CURL_IMPERSONATE)
        try:  # "zahriatie" - ziska cf_clearance cookie z homepage
            _CURL_SESSION.get(FF_BASE_URL, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
        except Exception as exc:  # pragma: no cover - best effort
            log.debug("Zahrievaci request na homepage zlyhal: %s", exc)
    return _CURL_SESSION


def _http_get(url: str, *, use_cache: bool = True, ajax: bool = False) -> str:
    """GET s cache-ovanim a fallbackom pri blokovani Cloudflare.

    ``ajax=True`` posle hlavicku ``X-Requested-With`` - to potrebuje interny
    endpoint "open detail", inak by ForexFactory vratil celu HTML stranku.

    Strategie sa skusaju v poradi: najprv rychly ``httpx``, a ak vrati 403
    (typicky Cloudflare), skusi sa ``curl_cffi`` s fingerprintom prehliadaca.
    """
    if use_cache:
        cached = cache.get(url)
        if cached is not None:
            log.debug("cache hit: %s", url)
            return cached

    headers = AJAX_HEADERS if ajax else BROWSER_HEADERS
    host = urlparse(url).netloc

    strategies: list[tuple[str, callable]] = [("httpx", _fetch_httpx)]
    if curl_requests is not None:
        strategies.append(("curl_cffi", _fetch_curl_cffi))

    # Ak uz vieme, ktora strategia na tomto hoste funguje, skusime ju prvu.
    # Bez toho by kazdy request na forexfactory.com platil zbytocny 403 navyse.
    preferred = _WORKING_STRATEGY.get(host)
    if preferred:
        strategies.sort(key=lambda item: item[0] != preferred)

    problems: list[str] = []
    for name, strategy in strategies:
        log.debug("GET %s (ajax=%s, strategia=%s)", url, ajax, name)
        try:
            text = strategy(url, headers)
        except ForexFactoryError as exc:
            problems.append(f"{name}: {exc}")
            continue
        if _WORKING_STRATEGY.get(host) != name:
            log.debug("Host %s odteraz obsluhuje strategia %s", host, name)
            _WORKING_STRATEGY[host] = name
        if use_cache:
            cache.set(url, text)
        return text

    _WORKING_STRATEGY.pop(host, None)  # zapamataná strategia prestala fungovat

    hint = ""
    if curl_requests is None and any("403" in p for p in problems):
        hint = (
            " | TIP: vyzera to na blokovanie Cloudflare. Nainstaluj obchadzku "
            "fingerprintu: pip install curl_cffi"
        )
    raise ForexFactoryError(f"Nepodarilo sa stiahnut {url}: {'; '.join(problems)}{hint}")


# ---------------------------------------------------------------------------
# Zdroj 1: JSON feed
# ---------------------------------------------------------------------------

def _date_label(moment: Optional[datetime]) -> str:
    """'Mon Aug 3' - bez platformovo zavislych %-d direktiv."""
    if moment is None:
        return ""
    return f"{moment.strftime('%a %b')} {moment.day}"


def _time_label(moment: Optional[datetime]) -> str:
    """'10:00am' - bez platformovo zavislych %-I direktiv."""
    if moment is None:
        return ""
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d}{'am' if moment.hour < 12 else 'pm'}"


def fetch_feed(scope: str = "thisweek") -> list[CalendarEvent]:
    """Stiahne tyzdenny JSON feed a prevedie ho na `CalendarEvent`."""
    raw = _http_get(FF_JSON_FEED.format(scope=scope))
    try:
        rows = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ForexFactoryError(f"Feed {scope} nevratil platny JSON") from exc
    return [_event_from_feed_row(row) for row in rows]


def _event_from_feed_row(row: dict) -> CalendarEvent:
    dt: Optional[datetime] = None
    raw_date = row.get("date")
    if raw_date:
        try:
            dt = datetime.fromisoformat(raw_date).astimezone(timezone.utc)
        except ValueError:
            dt = None
    local = dt.astimezone(FF_TZ) if dt else None
    return CalendarEvent(
        title=row.get("title", ""),
        currency=row.get("country", ""),
        impact=Impact.parse(row.get("impact")),
        datetime_utc=dt,
        date_label=_date_label(local),
        time_label=_time_label(local),
        forecast=row.get("forecast", "") or "",
        previous=row.get("previous", "") or "",
    )


# ---------------------------------------------------------------------------
# Zdroj 2: HTML kalendar (kvoli event_id + actual)
# ---------------------------------------------------------------------------

def _extract_component_state(html_text: str) -> Optional[dict]:
    """Vytiahne JSON z ``window.calendarComponentStates[...] = {...};``."""
    marker = re.search(r"calendarComponentStates\[\d+\]\s*=\s*\{", html_text)
    if not marker:
        return None
    start = marker.end() - 1
    depth, in_string, escape = 0, False, False
    for index in range(start, len(html_text)):
        char = html_text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html_text[start : index + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _events_from_component_state(state: dict) -> list[CalendarEvent]:
    events: list[CalendarEvent] = []
    for day in state.get("days", []) or []:
        date_label = str(day.get("date", "") or "")
        date_label = re.sub(r"<[^>]+>", " ", date_label).strip()
        for raw in day.get("events", []) or []:
            timestamp = raw.get("dateline")
            dt = (
                datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
                if isinstance(timestamp, (int, float, str)) and str(timestamp).isdigit()
                else None
            )
            events.append(
                CalendarEvent(
                    event_id=raw.get("id"),
                    title=raw.get("name", "") or "",
                    currency=raw.get("currency", "") or "",
                    impact=Impact.parse(raw.get("impactTitle") or raw.get("impactClass")),
                    datetime_utc=dt,
                    date_label=date_label,
                    time_label=raw.get("timeLabel", "") or "",
                    actual=str(raw.get("actual", "") or ""),
                    forecast=str(raw.get("forecast", "") or ""),
                    previous=str(raw.get("previous", "") or ""),
                )
            )
    return events


def _events_from_table(html_text: str) -> list[CalendarEvent]:
    """Zalozny parser klasickej HTML tabulky kalendara."""
    soup = BeautifulSoup(html_text, "html.parser")
    events: list[CalendarEvent] = []
    current_date, current_time = "", ""

    for row in soup.select("tr.calendar__row"):
        title_node = row.select_one(".calendar__event-title") or row.select_one(
            "td.calendar__event"
        )
        if title_node is None:
            continue
        title = title_node.get_text(strip=True)
        if not title:
            continue

        def cell(name: str) -> str:
            node = row.select_one(f"td.calendar__{name}")
            return node.get_text(strip=True) if node else ""

        current_date = cell("date") or current_date
        current_time = cell("time") or current_time

        impact_node = row.select_one("td.calendar__impact span")
        impact_raw = ""
        if impact_node is not None:
            impact_raw = impact_node.get("title") or " ".join(impact_node.get("class", []))

        raw_id = row.get("data-event-id")
        events.append(
            CalendarEvent(
                event_id=int(raw_id) if raw_id and str(raw_id).isdigit() else None,
                title=title,
                currency=cell("currency"),
                impact=Impact.parse(impact_raw),
                date_label=current_date,
                time_label=current_time,
                actual=cell("actual"),
                forecast=cell("forecast"),
                previous=cell("previous"),
            )
        )
    return events


def fetch_calendar_html(start: date, end: date) -> list[CalendarEvent]:
    """Stiahne HTML kalendara a vrati udalosti vratane ``event_id``."""
    html_text = _http_get(_ff_url_for(start, end))
    state = _extract_component_state(html_text)
    if state:
        events = _events_from_component_state(state)
        if events:
            return events
    return _events_from_table(html_text)


# ---------------------------------------------------------------------------
# Spojenie zdrojov
# ---------------------------------------------------------------------------

def _in_range(event: CalendarEvent, start: date, end: date) -> bool:
    if event.datetime_utc is None:
        return True  # bez casu nevieme filtrovat -> radsej ponechame
    local_date = event.datetime_utc.astimezone(FF_TZ).date()
    return start <= local_date <= end


def get_events(
    period: str = "this_week",
    currencies: Optional[Iterable[str]] = None,
    min_impact: str = "low",
    reference: Optional[date] = None,
) -> list[CalendarEvent]:
    """Hlavna funkcia: vrati udalosti za obdobie, zoradene podla casu.

    Kombinuje JSON feed (presne casy, spolahlivy impact) s HTML strankou
    (``event_id``, uz zverejnene ``actual`` hodnoty).
    """
    start, end, _ = resolve_period(period, reference)

    events: list[CalendarEvent] = []
    feed_error: Optional[Exception] = None
    for scope in _feed_scopes_for(start, end, reference):
        try:
            events.extend(fetch_feed(scope))
        except ForexFactoryError as exc:  # pragma: no cover - siet
            feed_error = exc
            log.warning("feed %s zlyhal: %s", scope, exc)

    html_events: list[CalendarEvent] = []
    try:
        html_events = fetch_calendar_html(start, end)
    except ForexFactoryError as exc:  # pragma: no cover - siet
        log.warning("HTML kalendar zlyhal: %s", exc)

    if not events:
        if not html_events:
            raise ForexFactoryError(
                "Nepodarilo sa ziskat data ani z JSON feedu, ani z HTML kalendara."
                + (f" ({feed_error})" if feed_error else "")
            )
        events = html_events
    else:
        _merge_ids(events, html_events)

    result = [e for e in events if _in_range(e, start, end)]
    result = _deduplicate(result)

    threshold = Impact.parse(min_impact).rank
    result = [e for e in result if e.impact.rank >= threshold]

    if currencies:
        wanted = {c.strip().upper() for c in currencies if c and c.strip()}
        if wanted:
            result = [e for e in result if e.currency.upper() in wanted or e.currency == "All"]

    result.sort(key=lambda e: (e.datetime_utc or datetime.max.replace(tzinfo=timezone.utc)))
    return result


def _merge_ids(events: list[CalendarEvent], html_events: list[CalendarEvent]) -> None:
    """Doplni ``event_id`` (a ``actual``) z HTML do udalosti z feedu."""
    index: dict[tuple[str, str], CalendarEvent] = {}
    for html_event in html_events:
        if not html_event.event_id:
            continue
        index.setdefault((html_event.currency.upper(), _norm(html_event.title)), html_event)

    for event in events:
        match = index.get((event.currency.upper(), _norm(event.title)))
        if match is None:
            continue
        event.event_id = match.event_id
        if match.actual and not event.actual:
            event.actual = match.actual


def _deduplicate(events: list[CalendarEvent]) -> list[CalendarEvent]:
    seen: set[tuple] = set()
    unique: list[CalendarEvent] = []
    for event in events:
        key = (
            event.currency.upper(),
            _norm(event.title),
            event.datetime_utc.isoformat() if event.datetime_utc else event.time_label,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(event)
    return unique


def search_events(
    query: str,
    period: str = "this_week",
    reference: Optional[date] = None,
) -> list[CalendarEvent]:
    """Fulltextove hladanie v nazvoch udalosti v danom obdobi."""
    needle = _norm(query)
    if not needle:
        return []
    return [
        event
        for event in get_events(period, min_impact="none", reference=reference)
        if needle in _norm(event.title)
    ]


# ---------------------------------------------------------------------------
# Zdroj 3: "open detail"
# ---------------------------------------------------------------------------

def _html_to_text(fragment: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", fragment or "")
    text = re.sub(r"<[^>]+>", "", text)
    return html_lib.unescape(text).strip()


def _links_from(fragment: str) -> list[str]:
    return re.findall(r'href="([^"]+)"', fragment or "")


def fetch_event_detail(event_id: int) -> EventDetail:
    """Nacita panel "open detail" pre konkretnu udalost."""
    url = FF_DETAIL_URL.format(event_id=int(event_id))
    raw = _http_get(url, ajax=True)
    try:
        payload = json.loads(raw).get("data", {})
    except json.JSONDecodeError as exc:
        raise ForexFactoryError(
            f"Detail udalosti {event_id} nevratil JSON (mozno neplatne ID)."
        ) from exc

    specs: list[EventSpec] = []
    source_url = ""
    for spec in sorted(payload.get("specs", []) or [], key=lambda s: s.get("order", 0)):
        title = _html_to_text(spec.get("title", ""))
        text = _html_to_text(spec.get("html", ""))
        if title.lower() == "source":
            links = _links_from(spec.get("html", ""))
            if links:
                source_url = links[0]
        if title and text:
            specs.append(EventSpec(title=title, text=text))

    history: list[HistoryPoint] = []
    for row in (payload.get("history", {}) or {}).get("events", []) or []:
        history.append(
            HistoryPoint(
                date=str(row.get("date", "")),
                actual=str(row.get("actual", "") or ""),
                forecast=str(row.get("forecast", "") or ""),
                previous=str(row.get("previous", "") or ""),
                revision=str(row.get("revision", "") or ""),
            )
        )

    return EventDetail(
        event_id=int(payload.get("event_id", event_id)),
        specs=specs,
        history=history,
        source_url=source_url,
    )


def to_user_tz(moment: Optional[datetime]) -> Optional[datetime]:
    """Prevedie cas do casovej zony pouzivatela (default Europe/Bratislava)."""
    return moment.astimezone(USER_TZ) if moment else None
