"""Testy MCP toolov - registracia a formatovanie vystupov."""

from datetime import date, datetime, timezone

import pytest

from ff_agent import ff_client, mcp_server
from ff_agent.models import CalendarEvent, Impact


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
    # Fixny "dnesok", aby boli testy deterministicke.
    monkeypatch.setattr(ff_client, "today_ff", lambda: date(2026, 8, 3))


async def test_all_tools_are_registered():
    tools = await mcp_server.mcp.list_tools()
    names = {tool.name for tool in tools}
    assert names == {
        "get_current_datetime",
        "get_calendar_events",
        "get_high_impact_events",
        "search_calendar_events",
        "get_event_details",
        "explain_event",
    }


async def test_every_tool_has_description():
    for tool in await mcp_server.mcp.list_tools():
        assert tool.description, f"Tool {tool.name} nema popis pre LLM"


def test_get_current_datetime_mentions_both_zones():
    output = mcp_server.get_current_datetime()
    assert "ForexFactory" in output
    assert "ISO datum" in output


def test_high_impact_tool_returns_only_red(patched_sources):
    output = mcp_server.get_high_impact_events(period="this_week")
    assert "ISM Manufacturing PMI" in output
    assert "Non-Farm Employment Change" in output
    assert "German Retail Sales" not in output
    assert "🔴" in output


def test_calendar_tool_groups_by_day(patched_sources):
    output = mcp_server.get_calendar_events(period="this_week", min_impact="none")
    assert output.count("---") >= 2  # aspon dva denne oddelovace
    assert "event_id=141585" in output


def test_calendar_tool_currency_filter(patched_sources):
    output = mcp_server.get_calendar_events(
        period="this_week", currencies=["EUR"], min_impact="none"
    )
    assert "German Retail Sales" in output
    assert "Non-Farm Employment Change" not in output


def test_search_tool(patched_sources):
    output = mcp_server.search_calendar_events(query="PMI", period="this_week")
    assert "ISM Manufacturing PMI" in output


def test_tools_return_error_string_instead_of_raising(monkeypatch):
    def boom(*args, **kwargs):
        raise ff_client.ForexFactoryError("siet je dole")

    monkeypatch.setattr(ff_client, "get_events", boom)
    output = mcp_server.get_high_impact_events(period="today")
    assert output.startswith("CHYBA:")


def test_explain_event_not_found(patched_sources):
    output = mcp_server.explain_event(event_name="Neexistujuca udalost", period="this_week")
    assert "nenasla" in output


def test_explain_event_combines_search_and_detail(patched_sources, monkeypatch, detail_payload):
    monkeypatch.setattr(ff_client, "_http_get", lambda url, **kw: detail_payload)
    output = mcp_server.explain_event(event_name="ISM Manufacturing", period="this_week")
    assert "Usual Effect" in output
    assert "Why Traders Care" in output


def test_event_formatting_marks_impact():
    event = CalendarEvent(
        event_id=1,
        title="Test",
        currency="USD",
        impact=Impact.HIGH,
        datetime_utc=datetime(2026, 8, 7, 12, 30, tzinfo=timezone.utc),
    )
    assert "🔴" in mcp_server._format_event(event)
    event.impact = Impact.LOW
    assert "🟡" in mcp_server._format_event(event)


def test_empty_result_is_explained():
    assert "ziadne udalosti" in mcp_server._format_events([], "hlavicka")
