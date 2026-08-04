"""Datove modely (Pydantic) pre udalosti ekonomickeho kalendara."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Impact(str, Enum):
    """Dolezitost udalosti tak, ako ju farebne oznacuje ForexFactory.

    Na webe je to farebna ikonka v stlpci "Impact":
      * HIGH   -> cervena  (icon--ff-impact-red)   <- "dolezite udalosti"
      * MEDIUM -> oranzova (icon--ff-impact-ora)
      * LOW    -> zlta     (icon--ff-impact-yel)
      * NONE   -> seda     (icon--ff-impact-gra)   napr. bankove sviatky
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"

    @property
    def color(self) -> str:
        return {
            Impact.HIGH: "red",
            Impact.MEDIUM: "orange",
            Impact.LOW: "yellow",
            Impact.NONE: "grey",
        }[self]

    @property
    def rank(self) -> int:
        return {Impact.NONE: 0, Impact.LOW: 1, Impact.MEDIUM: 2, Impact.HIGH: 3}[self]

    @classmethod
    def parse(cls, raw: Optional[str]) -> "Impact":
        """Tolerantny parser - zvladne feed ("High"), CSS triedu aj title atribut."""
        if not raw:
            return cls.NONE
        text = raw.strip().lower()
        if "red" in text or "high" in text:
            return cls.HIGH
        if "ora" in text or "medium" in text:
            return cls.MEDIUM
        if "yel" in text or "low" in text:
            return cls.LOW
        return cls.NONE


class CalendarEvent(BaseModel):
    """Jeden riadok ekonomickeho kalendara."""

    event_id: Optional[int] = Field(
        None, description="Interne ID ForexFactory; potrebne pre nacitanie detailu."
    )
    title: str = Field(..., description="Nazov udalosti, napr. 'Non-Farm Employment Change'.")
    currency: str = Field(..., description="Mena / krajina, napr. 'USD', 'EUR', 'All'.")
    impact: Impact = Field(Impact.NONE, description="Dolezitost (cervena = high).")
    datetime_utc: Optional[datetime] = Field(None, description="Cas udalosti v UTC.")
    date_label: str = Field("", description="Datum tak, ako ho zobrazuje web, napr. 'Fri Aug 7'.")
    time_label: str = Field("", description="Cas alebo 'All Day' / 'Tentative'.")
    actual: str = ""
    forecast: str = ""
    previous: str = ""

    def to_line(self) -> str:
        """Kompaktny jednoriadkovy zapis pre LLM (setri tokeny)."""
        flag = "[!] " if self.impact is Impact.HIGH else ""
        when = (
            self.datetime_utc.isoformat() if self.datetime_utc else f"{self.date_label} {self.time_label}"
        )
        parts = [
            f"{flag}{when}",
            self.currency,
            self.impact.value,
            self.title,
        ]
        nums = []
        if self.actual:
            nums.append(f"actual={self.actual}")
        if self.forecast:
            nums.append(f"forecast={self.forecast}")
        if self.previous:
            nums.append(f"previous={self.previous}")
        if nums:
            parts.append(", ".join(nums))
        if self.event_id:
            parts.append(f"id={self.event_id}")
        return " | ".join(parts)


class EventSpec(BaseModel):
    """Jedna polozka z panelu 'open detail' (napr. 'Why Traders Care')."""

    title: str
    text: str


class HistoryPoint(BaseModel):
    """Historicky zaznam tej istej udalosti."""

    date: str
    actual: str = ""
    forecast: str = ""
    previous: str = ""
    revision: str = ""


class EventDetail(BaseModel):
    """Kompletny obsah panelu 'open detail' pre jednu udalost."""

    event_id: int
    title: str = ""
    specs: list[EventSpec] = Field(default_factory=list)
    history: list[HistoryPoint] = Field(default_factory=list)
    source_url: str = ""

    def to_markdown(self) -> str:
        lines = [f"# {self.title or f'Event {self.event_id}'}", ""]
        for spec in self.specs:
            lines.append(f"**{spec.title}:** {spec.text}")
        if self.history:
            lines += ["", "## Historia (poslednych pár vydaní)", ""]
            lines.append("| Datum | Actual | Forecast | Previous | Revizia |")
            lines.append("|---|---|---|---|---|")
            for h in self.history:
                lines.append(
                    f"| {h.date} | {h.actual or '-'} | {h.forecast or '-'} | "
                    f"{h.previous or '-'} | {h.revision or '-'} |"
                )
        if self.source_url:
            lines += ["", f"Zdroj: {self.source_url}"]
        return "\n".join(lines)
