# ForexFactory Calendar Agent


Agent postaveny na **LangGraph**, ktory odpoveda na otazky o ekonomickom kalendari
zo stranky [forexfactory.com](https://www.forexfactory.com/calendar). Nastroje nie su
"framework-specific" - su vystavene cez **MCP (Model Context Protocol)**, takze ich vie
pouzit lubovolny MCP klient.

## Co agent vie

- **"Ake dolezite udalosti nas cakaju tento tyzden?"** - vypise udalosti, ktore su na
  ForexFactory oznacene **cervenou** farbou (high impact).
- **"Co je zajtra?"** - kalendar na konkretny den, s filtrom na menu a dolezitost.
- **"Vysvetli mi Non-Farm Employment Change."** - prerozprava obsah panelu
  **"open detail"**: Source, Measures, Usual Effect, Frequency, Next Release,
  FF Notes, Why Traders Care, Derived Via + historiu poslednych vydani.

## Splnenie zadania

| Poziadavka | Riesenie |
|---|---|
| Framework | **LangGraph** (`create_react_agent`, graf model ↔ tools, checkpointer pre pamat) |
| Nastroje (tooly) | 6 nastrojov nad ekonomickym kalendarom |
| MCP namiesto framework-specific toolov | Vlastny **MCP server** (`ff_agent.mcp_server`), agent ho konzumuje cez `langchain-mcp-adapters` (stdio) |
| Odpovede cez LLM | **Claude** (`langchain-anthropic`) |
| Datove zdroje | Web scraping + interne JSON API ForexFactory + **SQLite** cache |

---

## Architektura

```
┌──────────────┐   otazka    ┌───────────────────────────┐
│  pouzivatel  │────────────▶│  CLI  (ff_agent.cli)      │
└──────────────┘             └────────────┬──────────────┘
                                          │
                             ┌────────────▼──────────────┐
                             │  LangGraph ReAct agent    │
                             │  ┌─────────┐  ┌────────┐  │
                             │  │  model  │◀▶│ tools  │  │   LLM = Claude
                             │  └─────────┘  └────────┘  │
                             └────────────┬──────────────┘
                                          │ MCP (stdio, JSON-RPC)
                             ┌────────────▼──────────────┐
                             │  MCP server               │
                             │  forexfactory-calendar    │
                             └────────────┬──────────────┘
                                          │
                             ┌────────────▼──────────────┐
                             │  datova vrstva ff_client  │
                             │  + SQLite TTL cache       │
                             └────────────┬──────────────┘
                          ┌───────────────┼────────────────┐
                          ▼               ▼                ▼
                    JSON feed       HTML kalendar     detail API
                  (impact, casy)    (event_id)       (open detail)
```

### Graf agenta (LangGraph)

```mermaid
graph TD
    START([__start__]) --> agent
    agent{{"agent<br/>(Claude + tool schema)"}}
    agent -->|tool_calls| tools["tools<br/>(6 MCP nastrojov)"]
    tools --> agent
    agent -->|ziadne tool_calls| END([__end__])
```

Realny diagram vypises prikazom `python -m ff_agent.cli --graph`.

### Datove zdroje

Kalendar sa cita z troch zdrojov, ktore sa navzajom doplnaju a zalohuju:

| # | Zdroj | Co poskytuje | Preco |
|---|---|---|---|
| 1 | `nfs.faireconomy.media/ff_calendar_{thisweek,nextweek,lastweek}.json` | nazov, mena, **absolutny cas s offsetom**, **impact**, forecast, previous | Oficialny verejny feed prevadzkovany majitelom ForexFactory - stabilny, bez rizika rozbitia pri redizajne |
| 2 | `forexfactory.com/calendar?week=aug2.2026` | **`event_id`**, uz zverejnene `actual` | Jediny zdroj, ktory nesie ID potrebne pre detail. Parsuje sa primarne JS premenna `calendarComponentStates`, fallback je klasicka HTML tabulka |
| 3 | `forexfactory.com/calendar/details/0-<id>` | obsah panelu **"open detail"** + historia | Presne to, co web zobrazi po rozkliknuti udalosti |

Zdroje sa spajaju v `ff_client.get_events()`: casy a impact z (1), `event_id` z (2).
Ak jeden zdroj zlyha, agent stale odpoveda z toho druheho.

### Mapovanie farieb na `impact`

Farba ikonky v stlpci *Impact* na webe zodpoveda hodnote v nastrojoch:

| Farba na webe | CSS trieda | `impact` | Vyznam |
|---|---|---|---|
| 🔴 cervena | `icon--ff-impact-red` | `high` | **dolezite / market-moving udalosti** |
| 🟠 oranzova | `icon--ff-impact-ora` | `medium` | stredny dopad |
| 🟡 zlta | `icon--ff-impact-yel` | `low` | nizky dopad |
| ⚪ seda | `icon--ff-impact-gra` | `none` | sviatky, neekonomicke udalosti |

---

## MCP nastroje

| Nastroj | Popis |
|---|---|
| `get_current_datetime()` | Aktualny datum a cas (lokalne + v zone kalendara). Agent ho vola ako prvy pri relativnych obdobiach ("zajtra", "tento tyzden"). |
| `get_calendar_events(period, currencies, min_impact)` | Kompletny kalendar za obdobie, s filtrami. |
| `get_high_impact_events(period, currencies)` | **Len cervene udalosti** - hlavny nastroj pre otazku "co dolezite nas caka". |
| `search_calendar_events(query, period)` | Hladanie udalosti podla nazvu. |
| `get_event_details(event_id)` | Obsah panelu **"open detail"** + historia vydani. |
| `explain_event(event_name, period)` | Search + detail v jednom kroku (ked pouzivatel nema `event_id`). |

`period` prijima: `today`, `tomorrow`, `yesterday`, `this_week`, `next_week`,
`last_week`, `next_7_days`, konkretny datum `YYYY-MM-DD` alebo rozsah
`YYYY-MM-DD..YYYY-MM-DD`. Tyzden na ForexFactory zacina v **nedelu**.

---

## Instalacia

```bash
git clone https://github.com/graka-source/forexfactory-calendar-agent.git
cd forexfactory-calendar-agent

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
# alebo ako balik: pip install -e ".[dev]"

cp .env.example .env       # Windows: copy .env.example .env
```

Do `.env` doplni svoj `ANTHROPIC_API_KEY`.

## Spustenie

```bash
# interaktivny chat
python -m ff_agent.cli

# jedna otazka
python -m ff_agent.cli -q "Ake dolezite udalosti nas cakaju tento tyzden?"

# s vypisom volani nastrojov (dobre na demo)
python -m ff_agent.cli -v -q "Vysvetli mi Non-Farm Employment Change"

# zoznam MCP nastrojov / diagram grafu
python -m ff_agent.cli --tools
python -m ff_agent.cli --graph
```

### Ukazka

```
Ty > Ake dolezite udalosti nas cakaju tento tyzden?

  [tool] get_current_datetime({})
  [tool] get_high_impact_events({'period': 'this_week'})

Agent > Tento tyzden (3.-8.8.2026) su v kalendari tieto cervene udalosti:

  Utorok 4.8.  00:45  NZD  Employment Change q/q      forecast 0.1%  | previous 0.2%
  Utorok 4.8.  00:45  NZD  Unemployment Rate          forecast 5.4%  | previous 5.3%
  Piatok 7.8.  14:30  CAD  Employment Change          forecast 15.0K | previous 18.2K
  Piatok 7.8.  14:30  USD  Non-Farm Employment Change forecast 88K   | previous 57K
  ...

Najrusnejsi bude piatok - v jednej minute vychadzaju americke aj kanadske data
z trhu prace.
```

### MCP server samostatne

Server sa da pripojit aj do ineho MCP klienta (Claude Desktop, Cursor, ...):

```bash
python -m ff_agent.mcp_server          # stdio
python -m ff_agent.mcp_server --http   # streamable HTTP
```

`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "forexfactory": {
      "command": "python",
      "args": ["-m", "ff_agent.mcp_server"],
      "env": { "PYTHONPATH": "C:/cesta/k/forexfactory-agent/src" }
    }
  }
}
```

---

## Testy

```bash
pytest                 # 61 offline testov (fixtures, bez siete a bez LLM)
pytest -m live         # zive testy proti realnemu ForexFactory (treba internet)
```

Ak nieco nefunguje, spusti diagnostiku - otestuje vsetky tri zdroje kazdou
strategiou a povie, co presne zlyhava:

```bash
python scripts/diagnose_ff.py
```

### Cloudflare a `curl_cffi`

`forexfactory.com` je za Cloudflare, ktory blokuje nielen podla hlaviciek, ale aj
podla **TLS fingerprintu** (JA3). `httpx` pouziva OpenSSL a ma iny handshake ako
prehliadac, takze na HTML kalendar casto dostane `403 Forbidden`.

Preto ma `_http_get()` dve stratégie:

1. `httpx` - rychly, staci na JSON feed,
2. `curl_cffi` s `impersonate="chrome"` - napodobni TLS handshake realneho Chromu;
   spusta sa automaticky, ked prva stratégia vrati 403.

`curl_cffi` je v `requirements.txt`. Bez neho agent stale vypise zoznam udalosti
(feed nie je za Cloudflare), ale nedostane sa k `event_id`, a teda ani k detailom.

Pokryte je parsovanie vsetkych troch zdrojov, prevod obdobi na datumy
(vratane nedelneho zaciatku tyzdna), spajanie zdrojov, filtre, registracia
MCP nastrojov aj graceful degradacia pri vypadku siete.

---

## Struktura projektu

```
forexfactory-agent/
├── src/ff_agent/
│   ├── config.py       # konfiguracia, endpointy, HTTP hlavicky
│   ├── models.py       # Pydantic modely + enum Impact (mapovanie farieb)
│   ├── cache.py        # SQLite TTL cache s fallbackom na pamat
│   ├── ff_client.py    # datova vrstva - 3 zdroje, parsovanie, spajanie
│   ├── mcp_server.py   # MCP server so 6 nastrojmi
│   ├── prompts.py      # systemovy prompt agenta
│   ├── agent.py        # LangGraph ReAct agent + MCP klient
│   └── cli.py          # CLI / chat
├── tests/              # pytest (offline fixtures + live testy)
├── examples/sample_questions.md
├── requirements.txt
├── pyproject.toml
└── .env.example
```

## Poznamky k robustnosti

- **Viac zdrojov** - ak sa zmeni HTML ForexFactory, agent stale funguje z JSON feedu
  (a naopak); v ramci HTML je fallback z JS premennej na parsing tabulky.
- **Cache** - SQLite s TTL 15 minut setri requesty; pri neprístupnom disku
  automaticky prepne na in-memory.
- **Chyby nekoncia vynimkou** - nastroj vrati text `CHYBA: ...`, agent to prizna
  namiesto toho, aby si udaje vymyslel.
- **Casove zony** - feed vracia absolutny cas, agent ho prepocitava do
  `USER_TIMEZONE` (default `Europe/Bratislava`).
- **Ziadne investicne poradenstvo** - systemovy prompt to explicitne zakazuje.

## Licencia a zdroj dat

Projekt je vzdelavaci. Data pochadzaju z verejne dostupneho kalendara
Forex Factory® (Fair Economy, Inc.). Pouzivajte ich v sulade s ich
[podmienkami](https://www.forexfactory.com/notices#tos).
