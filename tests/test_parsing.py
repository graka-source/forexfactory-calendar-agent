"""Testy parsovania vsetkych troch zdrojov dat (offline, na fixtures)."""

import json
from datetime import date

import pytest

from ff_agent import ff_client
from ff_agent.models import Impact


# ---------------------------------------------------------------------------
# Impact - "cervena farba" na webe
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("High", Impact.HIGH),
        ("icon--ff-impact-red", Impact.HIGH),
        ("High Impact Expected", Impact.HIGH),
        ("Medium", Impact.MEDIUM),
        ("icon--ff-impact-ora", Impact.MEDIUM),
        ("Low", Impact.LOW),
        ("icon--ff-impact-yel", Impact.LOW),
        ("Holiday", Impact.NONE),
        ("icon--ff-impact-gra", Impact.NONE),
        (None, Impact.NONE),
    ],
)
def test_impact_parsing(raw, expected):
    assert Impact.parse(raw) is expected


def test_high_impact_is_red():
    assert Impact.HIGH.color == "red"
    assert Impact.HIGH.rank > Impact.MEDIUM.rank > Impact.LOW.rank > Impact.NONE.rank


# ---------------------------------------------------------------------------
# Zdroj 1: JSON feed
# ---------------------------------------------------------------------------

def test_feed_row_conversion(feed_rows):
    events = [ff_client._event_from_feed_row(row) for row in feed_rows]
    nfp = next(e for e in events if e.title == "Non-Farm Employment Change")
    assert nfp.currency == "USD"
    assert nfp.impact is Impact.HIGH
    assert nfp.datetime_utc.isoformat() == "2026-08-07T12:30:00+00:00"
    assert nfp.forecast == "88K"
    assert "Aug 7" in nfp.date_label
    assert nfp.time_label == "8:30am"


def test_feed_holiday_has_no_impact(feed_rows):
    events = [ff_client._event_from_feed_row(row) for row in feed_rows]
    holiday = next(e for e in events if e.title == "Bank Holiday")
    assert holiday.impact is Impact.NONE


# ---------------------------------------------------------------------------
# Zdroj 2: HTML kalendar
# ---------------------------------------------------------------------------

def test_component_state_extraction(calendar_html):
    state = ff_client._extract_component_state(calendar_html)
    assert state is not None
    events = ff_client._events_from_component_state(state)
    assert [e.event_id for e in events] == [141585, 141590]
    assert events[0].impact is Impact.HIGH
    assert events[1].impact is Impact.LOW


def test_table_fallback_parser(calendar_html):
    """Ak sa JS premenna zmeni, musi fungovat parsing HTML tabulky."""
    events = ff_client._events_from_table(calendar_html)
    assert len(events) == 2
    ism = events[0]
    assert ism.event_id == 141585
    assert ism.currency == "USD"
    assert ism.impact is Impact.HIGH
    assert ism.forecast == "54.0"
    # Druhy riadok nema vlastnu bunku s datumom -> musi sa prebrat z predosleho.
    assert events[1].date_label == ism.date_label


def test_table_parser_survives_missing_state():
    assert ff_client._extract_component_state("<html>nic tu nie je</html>") is None


# ---------------------------------------------------------------------------
# Zdroj 3: "open detail"
# ---------------------------------------------------------------------------

def test_event_detail_parsing(detail_payload, monkeypatch):
    monkeypatch.setattr(ff_client, "_http_get", lambda url, **kw: detail_payload)
    detail = ff_client.fetch_event_detail(141585)

    titles = [s.title for s in detail.specs]
    assert "Source" in titles
    assert "Measures" in titles
    assert "Usual Effect" in titles
    # "Why Traders<br>Care" -> HTML tagy musia zmiznut
    assert "Why Traders Care" in titles

    why = next(s for s in detail.specs if s.title == "Why Traders Care")
    assert "<" not in why.text
    assert "leading indicator" in why.text

    assert detail.source_url.startswith("https://www.ismworld.org")
    assert len(detail.history) == 2
    assert detail.history[0].actual == "53.3"

    markdown = detail.to_markdown()
    assert "Usual Effect" in markdown
    assert "| Datum |" in markdown


def test_event_detail_invalid_json(monkeypatch):
    monkeypatch.setattr(ff_client, "_http_get", lambda url, **kw: "<html>Cloudflare</html>")
    with pytest.raises(ff_client.ForexFactoryError):
        ff_client.fetch_event_detail(1)


# ---------------------------------------------------------------------------
# Spajanie zdrojov + filtre
# ---------------------------------------------------------------------------

@pytest.fixture
def patched_sources(monkeypatch, feed_rows, calendar_html):
    monkeypatch.setattr(
        ff_client, "fetch_feed", lambda scope="thisweek": [
            ff_client._event_from_feed_row(row) for row in feed_rows
        ]
    )
    monkeypatch.setattr(
        ff_client,
        "fetch_calendar_html",
        lambda start, end: ff_client._events_from_component_state(
            ff_client._extract_component_state(calendar_html)
        ),
    )


def test_get_events_merges_event_ids(patched_sources):
    events = ff_client.get_events("this_week", min_impact="none", reference=date(2026, 8, 3))
    ism = next(e for e in events if e.title == "ISM Manufacturing PMI")
    assert ism.event_id == 141585, "event_id z HTML sa musi doplnit do zaznamu z feedu"


def test_get_events_sorted_chronologically(patched_sources):
    events = ff_client.get_events("this_week", min_impact="none", reference=date(2026, 8, 3))
    times = [e.datetime_utc for e in events if e.datetime_utc]
    assert times == sorted(times)


def test_high_impact_filter(patched_sources):
    events = ff_client.get_events("this_week", min_impact="high", reference=date(2026, 8, 3))
    assert {e.title for e in events} == {
        "ISM Manufacturing PMI",
        "Non-Farm Employment Change",
    }
    assert all(e.impact is Impact.HIGH for e in events)


def test_currency_filter(patched_sources):
    events = ff_client.get_events(
        "this_week", currencies=["EUR"], min_impact="none", reference=date(2026, 8, 3)
    )
    assert {e.currency for e in events} <= {"EUR", "All"}


def test_day_filter_returns_single_day(patched_sources):
    events = ff_client.get_events("2026-08-07", min_impact="none", reference=date(2026, 8, 3))
    assert [e.title for e in events] == ["Non-Farm Employment Change"]


def test_search_events(patched_sources):
    found = ff_client.search_events("non-farm", "this_week", reference=date(2026, 8, 3))
    assert len(found) == 1
    assert found[0].event_id is None or isinstance(found[0].event_id, int)


def test_deduplication_of_overlapping_sources(patched_sources):
    events = ff_client.get_events("this_week", min_impact="none", reference=date(2026, 8, 3))
    keys = [(e.currency, e.title, e.datetime_utc) for e in events]
    assert len(keys) == len(set(keys))
