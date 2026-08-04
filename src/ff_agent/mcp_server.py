"""MCP server nad ekonomickym kalendarom ForexFactory.

Namiesto "framework-specific" toolov su nastroje vystavene cez **Model Context
Protocol**, takze ich vie pouzit lubovolny MCP klient (nas LangGraph agent,
Claude Desktop, Cursor, ...).

Spustenie:
    python -m ff_agent.mcp_server            # stdio transport (default)
    python -m ff_agent.mcp_server --http     # streamable HTTP na :8000
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from typing import Annotated, Optional

from pydantic import Field

try:  # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP as McpServerClass
except ImportError:  # MCP Python SDK 2.x premenoval FastMCP na MCPServer
    from mcp.server.mcpserver import MCPServer as McpServerClass

from . import ff_client
from .config import USER_TIMEZONE
from .ff_client import FF_TZ, USER_TZ, ForexFactoryError
from .models import CalendarEvent, Impact

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
log = logging.getLogger("ff-mcp")

mcp = McpServerClass(
    "forexfactory-calendar",
    instructions=(
        "Nastroje na citanie ekonomickeho kalendara z forexfactory.com. "
        "Dolezite (market-moving) udalosti su na webe oznacene CERVENOU farbou "
        "a v tychto nastrojoch maju impact='high'."
    ),
)

Period = Annotated[
    str,
    Field(
        default="this_week",
        description=(
            "Obdobie: 'today', 'tomorrow', 'yesterday', 'this_week', 'next_week', "
            "'last_week', 'next_7_days', konkretny datum 'YYYY-MM-DD' alebo rozsah "
            "'YYYY-MM-DD..YYYY-MM-DD'. Tyzden na ForexFactory zacina v nedelu."
        ),
    ),
]


# ---------------------------------------------------------------------------
# Formatovanie vystupov pre LLM
# ---------------------------------------------------------------------------

def _format_event(event: CalendarEvent) -> str:
    local = ff_client.to_user_tz(event.datetime_utc)
    when = (
        local.strftime("%a %d.%m.%Y %H:%M")
        if local
        else f"{event.date_label} {event.time_label}".strip()
    )
    marker = "🔴" if event.impact is Impact.HIGH else {
        Impact.MEDIUM: "🟠", Impact.LOW: "🟡", Impact.NONE: "⚪"
    }[event.impact]
    bits = [f"{marker} {when} | {event.currency} | {event.title}"]
    numbers = [
        f"{label}={value}"
        for label, value in (
            ("actual", event.actual),
            ("forecast", event.forecast),
            ("previous", event.previous),
        )
        if value
    ]
    if numbers:
        bits.append("   " + ", ".join(numbers))
    if event.event_id:
        bits.append(f"   event_id={event.event_id}")
    return "\n".join(bits)


def _format_events(events: list[CalendarEvent], header: str) -> str:
    if not events:
        return f"{header}\n\n(ziadne udalosti nezodpovedaju zadanym kritetiam)"
    lines = [header, f"Casy su v zone {USER_TIMEZONE}. 🔴 = high impact (cervena na webe).", ""]
    current_day = None
    for event in events:
        local = ff_client.to_user_tz(event.datetime_utc)
        day = local.date() if local else None
        if day != current_day:
            current_day = day
            lines.append("")
            lines.append(f"--- {local.strftime('%A %d.%m.%Y') if local else 'Neurceny datum'} ---")
        lines.append(_format_event(event))
    return "\n".join(lines).strip()


def _safe(fn, *args, **kwargs) -> str:
    try:
        return fn(*args, **kwargs)
    except (ForexFactoryError, ValueError) as exc:
        return f"CHYBA: {exc}"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_current_datetime() -> str:
    """Vrati aktualny datum a cas.

    Pouzi VZDY ako prvy krok, ked sa pouzivatel pyta na "dnes", "zajtra",
    "tento tyzden" a podobne relativne obdobia.
    """
    now_user = datetime.now(USER_TZ)
    now_ff = datetime.now(FF_TZ)
    return (
        f"Lokalny cas pouzivatela ({USER_TIMEZONE}): {now_user.strftime('%A %d.%m.%Y %H:%M %Z')}\n"
        f"Cas kalendara ForexFactory (America/New_York): "
        f"{now_ff.strftime('%A %d.%m.%Y %H:%M %Z')}\n"
        f"ISO datum (FF): {now_ff.date().isoformat()}"
    )


@mcp.tool()
def get_calendar_events(
    period: Period = "this_week",
    currencies: Annotated[
        Optional[list[str]],
        Field(default=None, description="Filter mien, napr. ['USD','EUR']. None = vsetky."),
    ] = None,
    min_impact: Annotated[
        str,
        Field(
            default="low",
            description="Minimalna dolezitost: 'none' | 'low' | 'medium' | 'high'.",
        ),
    ] = "low",
) -> str:
    """Vrati udalosti ekonomickeho kalendara ForexFactory za zvolene obdobie.

    Kazda udalost obsahuje cas, menu, dolezitost (impact), actual/forecast/previous
    a `event_id`, ktore sa da poslat do `get_event_details`.
    """

    def run() -> str:
        start, end, label = ff_client.resolve_period(period)
        events = ff_client.get_events(period, currencies=currencies, min_impact=min_impact)
        header = (
            f"Kalendar ForexFactory - {label} ({start.isoformat()} az {end.isoformat()}), "
            f"min_impact={min_impact}, pocet={len(events)}"
        )
        return _format_events(events, header)

    return _safe(run)


@mcp.tool()
def get_high_impact_events(
    period: Period = "this_week",
    currencies: Annotated[
        Optional[list[str]],
        Field(default=None, description="Filter mien, napr. ['USD']. None = vsetky."),
    ] = None,
) -> str:
    """Vrati LEN dolezite udalosti - tie, ktore su na ForexFactory CERVENE.

    Toto je hlavny nastroj pre otazky typu "ake dolezite udalosti nas cakaju
    tento tyzden / zajtra".
    """

    def run() -> str:
        start, end, label = ff_client.resolve_period(period)
        events = ff_client.get_events(period, currencies=currencies, min_impact="high")
        header = (
            f"🔴 Dolezite (cervene / high impact) udalosti - {label} "
            f"({start.isoformat()} az {end.isoformat()}), pocet={len(events)}"
        )
        return _format_events(events, header)

    return _safe(run)


@mcp.tool()
def search_calendar_events(
    query: Annotated[str, Field(description="Cast nazvu udalosti, napr. 'Non-Farm' alebo 'CPI'.")],
    period: Period = "this_week",
) -> str:
    """Najde udalosti podla nazvu v danom obdobi (fulltext nad nazvami)."""

    def run() -> str:
        events = ff_client.search_events(query, period)
        return _format_events(events, f"Vysledky hladania '{query}' ({period}): {len(events)}")

    return _safe(run)


@mcp.tool()
def get_event_details(
    event_id: Annotated[
        int,
        Field(description="ID udalosti ziskane z get_calendar_events / get_high_impact_events."),
    ],
) -> str:
    """Vrati obsah panelu "open detail" pre konkretnu udalost.

    Presne to, co ForexFactory zobrazi po rozkliknuti udalosti: Source, Measures,
    Usual Effect, Frequency, Next Release, FF Notes, Why Traders Care, Derived Via,
    plus historia poslednych vydani (actual / forecast / previous / revizie).
    """

    def run() -> str:
        detail = ff_client.fetch_event_detail(event_id)
        return detail.to_markdown()

    return _safe(run)


@mcp.tool()
def explain_event(
    event_name: Annotated[str, Field(description="Nazov udalosti, napr. 'ISM Manufacturing PMI'.")],
    period: Period = "this_week",
) -> str:
    """Najde udalost podla nazvu a rovno vrati jej detail (search + details v jednom kroku).

    Pouzi, ked sa pouzivatel pyta "co znamena X" alebo "vysvetli mi X",
    bez toho, aby mal k dispozicii event_id.
    """

    def run() -> str:
        matches = ff_client.search_events(event_name, period)
        if not matches:
            return (
                f"Udalost '{event_name}' sa v obdobi '{period}' nenasla. "
                f"Skus ine obdobie alebo inu cast nazvu."
            )
        with_id = [m for m in matches if m.event_id]
        if not with_id:
            return (
                _format_events(matches, f"Nasiel som udalosti pre '{event_name}':")
                + "\n\nDetail sa neda nacitat - ForexFactory k tymto zaznamom nevratil event_id."
            )
        target = with_id[0]
        detail = ff_client.fetch_event_detail(target.event_id)
        detail.title = f"{target.currency} - {target.title}"
        head = _format_events([target], "Najdena udalost:")
        return f"{head}\n\n{detail.to_markdown()}"

    return _safe(run)


def main() -> None:
    transport = "streamable-http" if "--http" in sys.argv else "stdio"
    log.info("Spustam ForexFactory MCP server (transport=%s)", transport)
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
