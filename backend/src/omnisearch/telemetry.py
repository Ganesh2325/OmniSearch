"""Local store of real search executions, and the analytics computed from them.

Every number shown on the Analytics page comes from rows written here by actual provider calls.
Query text is not stored (only a salted hash is kept to count repeats), so the file holds no search history.
Quality scores such as relevance or NDCG are NOT produced here: they need human-reviewed judgments (see
``omnisearch.benchmarks``), and none exist yet.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omnisearch.analysis.compare import canonical_url
from omnisearch.benchmarks.metrics import percentile
from omnisearch.domain.models import ExecutionStatus, ProviderResponse

DEFAULT_DB = Path(os.environ.get("OMNISEARCH_DB", Path.home() / ".omnisearch" / "telemetry.sqlite3"))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS executions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  provider TEXT NOT NULL,
  mode TEXT NOT NULL,
  compare_id TEXT,
  status TEXT NOT NULL,
  error_kind TEXT,
  latency_ms INTEGER,
  attempts INTEGER NOT NULL DEFAULT 1,
  result_count INTEGER NOT NULL DEFAULT 0,
  domains INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL,
  cost_basis TEXT,
  urls TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_exec_provider_ts ON executions(provider, ts);
CREATE INDEX IF NOT EXISTS idx_exec_compare ON executions(compare_id);
CREATE TABLE IF NOT EXISTS shared_chats (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at REAL NOT NULL
);
"""


@dataclass(frozen=True)
class CostInfo:
    amount_usd: float | None
    basis: str  # provider_reported | price_book | unpriced | not_billed


class Telemetry:
    def __init__(self, path: str | Path = DEFAULT_DB) -> None:
        self.path = Path(path) if str(path) != ":memory:" else path
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.executescript(_SCHEMA)

    def record(self, resp: ProviderResponse, cost: CostInfo, mode: str = "single", compare_id: str | None = None) -> None:
        # A skipped call never reached the provider (no key, restricted, breaker open): not evidence about the provider.
        if resp.status == ExecutionStatus.SKIPPED:
            return
        urls = [canonical_url(r.url) for r in resp.results]
        domains = len({r.source_domain for r in resp.results if r.source_domain})
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO executions (ts, provider, mode, compare_id, status, error_kind, latency_ms, attempts, result_count, domains, cost_usd, cost_basis, urls)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), resp.provider, mode, compare_id, resp.status.value, resp.error_kind.value if resp.error_kind else None,
                 resp.metrics.latency_ms, resp.metrics.attempts, len(urls), domains, cost.amount_usd, cost.basis, json.dumps(urls)),
            )

    def clear(self) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM executions")

    def save_share(self, share_id: str, title: str, turns: list[dict[str, Any]]) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO shared_chats (id, title, payload, created_at) VALUES (?,?,?,?)",
                (share_id, title, json.dumps(turns), time.time()),
            )

    def get_share(self, share_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, title, payload, created_at FROM shared_chats WHERE id = ?",
                (share_id,),
            ).fetchone()
        if not row:
            return None
        return {"id": row[0], "title": row[1], "turns": json.loads(row[2]), "created_at": row[3]}

    def last_successes(self) -> set[str]:
        """Providers whose most recent recorded call succeeded."""
        with self._lock:
            rows = self._db.execute(
                "SELECT provider FROM executions WHERE status = 'success' AND id IN (SELECT MAX(id) FROM executions GROUP BY provider)"
            ).fetchall()
        return {r[0] for r in rows}

    # ---- analytics -----------------------------------------------------
    def _rows(self, since: float | None) -> list[Any]:
        with self._lock:
            cur = self._db.execute(
                "SELECT ts, provider, mode, compare_id, status, error_kind, latency_ms, attempts, result_count, domains, cost_usd, cost_basis, urls"
                " FROM executions WHERE ts >= ? ORDER BY ts", (since or 0,))
            return cur.fetchall()

    def summary(self, since: float | None = None) -> dict[str, Any]:
        rows = self._rows(since)
        by: dict[str, list[Any]] = defaultdict(list)
        for r in rows:
            by[r[1]].append(r)
        providers = []
        for pid, rs in by.items():
            ok = [r for r in rs if r[4] == "success"]
            lat = [r[6] for r in ok if r[6] is not None]
            priced = [r[10] for r in rs if r[10] is not None]
            unpriced = sum(1 for r in rs if r[10] is None and r[4] == "success")
            providers.append({
                "provider": pid,
                "requests": len(rs),
                "success": len(ok),
                "errors": sum(1 for r in rs if r[4] == "error"),
                "timeouts": sum(1 for r in rs if r[4] == "timeout"),
                "rate_limited": sum(1 for r in rs if r[4] == "rate_limited"),
                "success_rate": len(ok) / len(rs) if rs else None,
                "latency_ms": {"n": len(lat), "mean": sum(lat) / len(lat) if lat else None, "p50": percentile(lat, 50), "p95": percentile(lat, 95)},
                "avg_results": sum(r[8] for r in ok) / len(ok) if ok else None,
                "avg_domains": sum(r[9] for r in ok) / len(ok) if ok else None,
                "spend_usd": sum(priced) if priced else 0.0,
                "priced_requests": len(priced),
                "unpriced_successes": unpriced,
                "first_ts": rs[0][0], "last_ts": rs[-1][0],
            })
        providers.sort(key=lambda p: -p["requests"])
        return {"source": "live", "total_requests": len(rows), "providers": providers, "coverage": self.coverage(since)}

    def coverage(self, since: float | None = None) -> dict[str, Any]:
        """Unique-source contribution, computed only from compare runs where 2+ providers succeeded."""
        groups: dict[str, list[Any]] = defaultdict(list)
        for r in self._rows(since):
            if r[3] and r[4] == "success":
                groups[r[3]].append(r)
        per: dict[str, dict[str, float]] = defaultdict(lambda: {"runs": 0, "unique": 0, "distinct": 0})
        runs = 0
        for rs in groups.values():
            if len(rs) < 2:
                continue
            runs += 1
            sets = {r[1]: set(json.loads(r[12])) for r in rs}
            for pid, mine in sets.items():
                others = set().union(*(s for p, s in sets.items() if p != pid))
                per[pid]["runs"] += 1
                per[pid]["distinct"] += len(mine)
                per[pid]["unique"] += len(mine - others)
        return {
            "compare_runs": runs,
            "providers": [
                {"provider": pid, "runs": int(v["runs"]), "unique_share": (v["unique"] / v["distinct"]) if v["distinct"] else None}
                for pid, v in per.items()
            ],
        }
