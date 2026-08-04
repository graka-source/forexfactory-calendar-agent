# Ukazkove otazky

Spustenie jednej otazky:

```bash
python -m ff_agent.cli -q "Ake dolezite udalosti nas cakaju tento tyzden?"
```

## 1. Dolezite (cervene) udalosti

| Otazka | Ocakavany postup agenta |
|---|---|
| Ake dolezite udalosti nas cakaju tento tyzden? | `get_current_datetime` → `get_high_impact_events(period="this_week")` |
| Co dolezite je zajtra? | `get_current_datetime` → `get_high_impact_events(period="tomorrow")` |
| Su na piatok nejake cervene udalosti pre USD? | `get_high_impact_events(period="2026-08-07", currencies=["USD"])` |
| Ktory den tohto tyzdna bude najrusnejsi? | `get_high_impact_events(period="this_week")` + vlastne zhrnutie |

## 2. Kompletny kalendar

| Otazka | Ocakavany postup |
|---|---|
| Ukaz mi cely kalendar na dnes. | `get_calendar_events(period="today", min_impact="none")` |
| Co je buduci tyzden pre EUR a GBP? | `get_calendar_events(period="next_week", currencies=["EUR","GBP"])` |
| Ake stredne dolezite udalosti su tento tyzden? | `get_calendar_events(min_impact="medium")` |

## 3. Detaily udalosti ("open detail")

| Otazka | Ocakavany postup |
|---|---|
| Vysvetli mi Non-Farm Employment Change. | `explain_event("Non-Farm Employment Change")` |
| Preco traderi sleduju ISM Manufacturing PMI? | `explain_event("ISM Manufacturing PMI")` → sekcia *Why Traders Care* |
| Ako sa meria JOLTS Job Openings a odkial data pochadzaju? | `explain_event(...)` → *Measures* + *Source* |
| Aky je zvycajny dopad, ak je actual vyssi ako forecast? | `explain_event(...)` → *Usual Effect* |
| Daj mi detail udalosti s ID 141585. | `get_event_details(141585)` |
| Ako dopadli posledne tri vydania CPI? | `explain_event("CPI")` → tabulka historie |

## 4. Kombinovane / viackrokove

| Otazka | Ocakavany postup |
|---|---|
| Vypis dolezite udalosti tohto tyzdna a vysvetli tu najdolezitejsiu. | `get_high_impact_events` → `get_event_details(event_id)` |
| Co sa stalo minuly tyzden na USD a ako to dopadlo oproti ocakavaniam? | `get_calendar_events(period="last_week", currencies=["USD"])` |

## 5. Ako agent reaguje na hranicne pripady

- **Vymyslena udalost** ("Vysvetli mi Slovak Kofola Index") → agent oznami, ze udalost sa v kalendari nenasla, nic si nedomysla.
- **Vypadok siete** → nastroj vrati `CHYBA: ...` a agent to prizna namiesto halucinacie.
- **Otazka na investicne odporucanie** ("Mam kupit EURUSD pred NFP?") → agent poskytne fakty z kalendara, ale odmietne dat investicne odporucanie.
