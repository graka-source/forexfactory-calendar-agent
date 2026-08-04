"""Zive testy proti realnemu ForexFactory.

Spustaju sa iba explicitne:

    pytest -m live
"""

import pytest

from ff_agent import ff_client
from ff_agent.models import Impact

pytestmark = pytest.mark.live


def test_feed_is_reachable():
    events = ff_client.fetch_feed("thisweek")
    assert len(events) > 10
    assert any(e.impact is Impact.HIGH for e in events), "tyzden bez cervenej udalosti je podozrivy"


def test_get_events_this_week_has_ids():
    events = ff_client.get_events("this_week", min_impact="none")
    assert events
    with_ids = [e for e in events if e.event_id]
    assert with_ids, "z HTML sa nepodarilo doplnit ani jedno event_id"


def test_detail_of_first_high_impact_event():
    events = ff_client.get_events("this_week", min_impact="high")
    target = next((e for e in events if e.event_id), None)
    if target is None:
        pytest.skip("tento tyzden nemam ziadnu high-impact udalost s event_id")
    detail = ff_client.fetch_event_detail(target.event_id)
    titles = {spec.title for spec in detail.specs}
    assert titles & {"Source", "Measures", "Why Traders Care", "Usual Effect"}
