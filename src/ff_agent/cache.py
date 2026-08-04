"""Jednoducha cache s TTL nad SQLite.

Kalendar sa meni radovo raz za hodiny, agent sa vsak pocas jednej konverzacie
pyta opakovane. Cache setri requesty na ForexFactory (a chrani pred rate-limitom).

Ak SQLite nie je pouzitelna (read-only priecinok, sietovy disk, docker volume),
trieda automaticky prepne na in-memory cache - agent musi fungovat vzdy.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from .config import CACHE_PATH, CACHE_TTL_SECONDS

log = logging.getLogger(__name__)

_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS http_cache (
    key        TEXT PRIMARY KEY,
    payload    TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
"""


class SqliteCache:
    """Persistentna cache; pri chybe I/O ticho degraduje na pamatovu."""

    def __init__(self, path: Path = CACHE_PATH, ttl: int = CACHE_TTL_SECONDS) -> None:
        self.path = Path(path)
        self.ttl = ttl
        self._memory: dict[str, tuple[str, float]] = {}
        self.persistent = self._try_init()

    # -- inicializacia ------------------------------------------------------

    def _try_init(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript(_SCHEMA)
            return True
        except (sqlite3.Error, OSError) as exc:
            log.warning(
                "SQLite cache (%s) nie je dostupna (%s) - pouzivam in-memory cache.",
                self.path,
                exc,
            )
            return False

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    # -- API ----------------------------------------------------------------

    def get(self, key: str) -> Optional[str]:
        row = self._read(key)
        if row is None:
            return None
        payload, fetched_at = row
        if time.time() - fetched_at > self.ttl:
            return None
        return payload

    def set(self, key: str, payload: str) -> None:
        with _LOCK:
            self._memory[key] = (payload, time.time())
            if not self.persistent:
                return
            try:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO http_cache (key, payload, fetched_at) "
                        "VALUES (?, ?, ?)",
                        (key, payload, time.time()),
                    )
            except (sqlite3.Error, OSError) as exc:  # pragma: no cover
                log.warning("Zapis do cache zlyhal (%s) - prepinam na in-memory.", exc)
                self.persistent = False

    def clear(self) -> None:
        with _LOCK:
            self._memory.clear()
            if not self.persistent:
                return
            try:
                with self._connect() as conn:
                    conn.execute("DELETE FROM http_cache")
            except (sqlite3.Error, OSError):  # pragma: no cover
                self.persistent = False

    # -- interne ------------------------------------------------------------

    def _read(self, key: str) -> Optional[tuple[str, float]]:
        with _LOCK:
            if self.persistent:
                try:
                    with self._connect() as conn:
                        row = conn.execute(
                            "SELECT payload, fetched_at FROM http_cache WHERE key = ?",
                            (key,),
                        ).fetchone()
                    if row is not None:
                        return row[0], row[1]
                except (sqlite3.Error, OSError) as exc:  # pragma: no cover
                    log.warning("Citanie z cache zlyhalo (%s).", exc)
                    self.persistent = False
            return self._memory.get(key)


cache = SqliteCache()
