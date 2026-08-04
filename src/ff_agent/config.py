"""Centralna konfiguracia projektu (nacitana z .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def diagnose_env() -> str:
    """Vysvetli, preco sa nenacital `.env` - najcastejsie chyby na Windows.

    Windows Explorer standardne skryva zname pripony, takze subor ulozeny
    Notepadom ako `.env.txt` vyzera ako `.env`. Toto je najcastejsi dovod,
    preco kluc "je nastaveny", ale program ho nevidi.
    """
    env_file = PROJECT_ROOT / ".env"
    if env_file.is_file():
        return (
            f"Subor {env_file} existuje, ale nie je v nom platny riadok "
            f"'ANTHROPIC_API_KEY=sk-ant-...'. Skontroluj preklepy, "
            f"uvodzovky navyse alebo medzery okolo '='."
        )

    candidates = sorted(
        p.name for p in PROJECT_ROOT.glob(".env*") if p.name != ".env.example"
    )
    lines = [f"Subor {env_file} neexistuje."]
    if candidates:
        lines.append(f"Nasiel som vsak: {', '.join(candidates)}")
        if any(name.endswith(".txt") for name in candidates):
            lines.append(
                "-> Windows skryva pripony: Notepad ulozil subor ako '.env.txt'. "
                "Premenuj ho:  Rename-Item .env.txt .env"
            )
    else:
        lines.append("Vytvor ho:  copy .env.example .env")
    return "\n".join(lines)

# ---------------------------------------------------------------------------
# ForexFactory endpointy
# ---------------------------------------------------------------------------

FF_BASE_URL = "https://www.forexfactory.com"

#: Verejny JSON feed prevadzkovany Fair Economy (majitel ForexFactory).
#: Obsahuje title / country / date / impact / forecast / previous.
FF_JSON_FEED = "https://nfs.faireconomy.media/ff_calendar_{scope}.json"

#: Interny JSON endpoint pouzivany tlacidlom "open detail" na webe.
FF_DETAIL_URL = FF_BASE_URL + "/calendar/details/0-{event_id}"

#: HTML stranka kalendara - jediny zdroj, ktory nesie `data-event-id`.
FF_CALENDAR_URL = FF_BASE_URL + "/calendar"

USER_AGENT = os.getenv(
    "FF_USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
)

#: Hlavicky pre bezne GET requesty (JSON feed, HTML stranka kalendara).
#: ForexFactory je za Cloudflare - chybajuce ``Sec-*`` hlavicky su jeden
#: zo signalov, podla ktorych rozlisuje skript od prehliadaca.
BROWSER_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "max-age=0",
    "Sec-Ch-Ua": '"Chromium";v="126", "Not.A/Brand";v="24", "Google Chrome";v="126"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

#: Hlavicky pre interny AJAX endpoint "open detail".
#: Bez ``X-Requested-With`` vracia ForexFactory HTML stranku namiesto JSON,
#: naopak na obycajnej stranke kalendara by tato hlavicka vratila len fragment.
AJAX_HEADERS = {
    **BROWSER_HEADERS,
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": FF_BASE_URL + "/calendar",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}
AJAX_HEADERS.pop("Sec-Fetch-User", None)
AJAX_HEADERS.pop("Upgrade-Insecure-Requests", None)
AJAX_HEADERS.pop("Cache-Control", None)

#: Ktoreho prehliadaca ma napodobnit curl_cffi (TLS/JA3 fingerprint).
CURL_IMPERSONATE = os.getenv("FF_IMPERSONATE", "chrome")

# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

CACHE_PATH = Path(os.getenv("FF_CACHE_PATH", PROJECT_ROOT / ".cache" / "ff_cache.sqlite"))
CACHE_TTL_SECONDS = int(os.getenv("FF_CACHE_TTL", "900"))  # 15 minut

# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5")
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "2048"))

#: Novsie modely (Sonnet 5 a dalsie) uz parameter `temperature` neprijimaju
#: a vratia 400 "temperature is deprecated for this model". Preto ho
#: NEPOSIELAME, pokial si ho pouzivatel vyslovne nenastavi v .env.
_raw_temperature = os.getenv("LLM_TEMPERATURE", "").strip()
LLM_TEMPERATURE = float(_raw_temperature) if _raw_temperature else None

# ---------------------------------------------------------------------------
# Ostatne
# ---------------------------------------------------------------------------

#: Casova zona, v ktorej ForexFactory publikuje kalendar (server time).
FF_TIMEZONE = "America/New_York"

#: Casova zona pouzivatela - v nej agent prezentuje casy udalosti.
USER_TIMEZONE = os.getenv("USER_TIMEZONE", "Europe/Bratislava")

HTTP_TIMEOUT = float(os.getenv("FF_HTTP_TIMEOUT", "20"))


@dataclass(frozen=True)
class Settings:
    """Read-only snapshot nastaveni (pohodlne pre testy a logovanie)."""

    ff_base_url: str = FF_BASE_URL
    user_timezone: str = USER_TIMEZONE
    ff_timezone: str = FF_TIMEZONE
    cache_ttl: int = CACHE_TTL_SECONDS
    llm_model: str = LLM_MODEL
    headers: dict = field(default_factory=lambda: dict(BROWSER_HEADERS))
    ajax_headers: dict = field(default_factory=lambda: dict(AJAX_HEADERS))


settings = Settings()
