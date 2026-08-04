"""Testy prekladu textovych obdobi na datumy."""

from datetime import date

import pytest

from ff_agent.ff_client import _feed_scopes_for, _ff_url_for, resolve_period

# Referencny den: pondelok 3.8.2026
REF = date(2026, 8, 3)


def test_today_and_tomorrow():
    assert resolve_period("today", REF)[:2] == (REF, REF)
    assert resolve_period("tomorrow", REF)[:2] == (date(2026, 8, 4), date(2026, 8, 4))
    assert resolve_period("yesterday", REF)[:2] == (date(2026, 8, 2), date(2026, 8, 2))


def test_week_starts_on_sunday():
    """ForexFactory zobrazuje tyzden od nedele do soboty."""
    start, end, _ = resolve_period("this_week", REF)
    assert start == date(2026, 8, 2)  # nedela
    assert end == date(2026, 8, 8)  # sobota


def test_next_and_last_week():
    assert resolve_period("next_week", REF)[:2] == (date(2026, 8, 9), date(2026, 8, 15))
    assert resolve_period("last_week", REF)[:2] == (date(2026, 7, 26), date(2026, 8, 1))


@pytest.mark.parametrize("alias", ["this week", "This-Week", "THIS_WEEK"])
def test_period_aliases_are_normalised(alias):
    assert resolve_period(alias, REF)[:2] == resolve_period("this_week", REF)[:2]


def test_explicit_date_and_range():
    assert resolve_period("2026-12-24", REF)[:2] == (date(2026, 12, 24), date(2026, 12, 24))
    assert resolve_period("2026-08-03..2026-08-05", REF)[:2] == (
        date(2026, 8, 3),
        date(2026, 8, 5),
    )


def test_invalid_period_raises():
    with pytest.raises(ValueError):
        resolve_period("niekedy nabuduce", REF)


def test_feed_scope_selection():
    assert _feed_scopes_for(date(2026, 8, 3), date(2026, 8, 8), REF) == ["thisweek"]
    assert _feed_scopes_for(date(2026, 8, 9), date(2026, 8, 15), REF) == ["nextweek"]
    assert _feed_scopes_for(date(2026, 8, 3), date(2026, 8, 10), REF) == [
        "thisweek",
        "nextweek",
    ]


def test_calendar_url_uses_day_or_week():
    assert _ff_url_for(REF, REF).endswith("?day=aug3.2026")
    assert _ff_url_for(date(2026, 8, 3), date(2026, 8, 8)).endswith("?week=aug2.2026")
