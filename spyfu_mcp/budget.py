"""A running total of what this server's calls have cost, and the monthly cap.

SpyFu bills per row returned. Each call adds its rows and estimated cost to a
small JSON file, one entry per calendar month (UTC, the way SpyFu bills). When
SPYFU_MONTHLY_BUDGET_USD or SPYFU_MONTHLY_ROW_LIMIT is set, a call that could
take the month over either cap is refused before it is sent. Plans priced per
1,000 rows suit the dollar cap; plans with a monthly allowance of rows ("units")
suit the row cap.

The total only knows about calls made through this server, and it is an
estimate from SpyFu's published prices. SpyFu's own figures are in the
spyfu_usage tool and on https://www.spyfu.com/account/api.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger("spyfu_mcp.budget")

WARN_AT = 0.8  # share of the cap at which the owner is told


def month_key(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


class Ledger:
    def __init__(self, data_dir: str, cap: float = 0.0, row_cap: int = 0) -> None:
        self.cap = float(cap)
        self.row_cap = int(row_cap)
        self.path = Path(data_dir) / "spend.json"
        self._lock = threading.Lock()
        self._months: Dict[str, Dict[str, float]] = {}
        self._can_save = True
        self._seen = None  # the file's modification time when last read
        self._load()

    def _refresh(self) -> None:
        """Pick up what another copy of this server has added to the file.

        Two apps on one computer (the Claude desktop app and Claude Code, say) each run
        their own copy and share this file. Without this, each would keep its own total
        and overwrite the other's, and the monthly caps would under-count.
        """
        if not self._can_save:
            return
        try:
            changed = self.path.stat().st_mtime_ns
        except OSError:
            return
        if changed != self._seen:
            self._load()

    def _load(self) -> None:
        try:
            self._seen = self.path.stat().st_mtime_ns
        except OSError:
            self._seen = None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._months = {str(k): dict(v) for k, v in data.items() if isinstance(v, dict)}
        except FileNotFoundError:
            pass
        except Exception as error:  # noqa: BLE001
            logger.warning("Could not read %s (%s); starting the total from zero", self.path, error)

    def _save(self) -> None:
        if not self._can_save:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._months, indent=1), encoding="utf-8")
            temporary.replace(self.path)
            self._seen = self.path.stat().st_mtime_ns
        except Exception as error:  # noqa: BLE001
            self._can_save = False
            logger.error(
                "Cannot save the spend total to %s (%s). It will reset when the server "
                "restarts, so the monthly cap is not reliable until this is fixed.",
                self.path, error,
            )

    def month(self, key: Optional[str] = None) -> Dict[str, float]:
        with self._lock:
            self._refresh()
            entry = self._months.get(key or month_key(), {})
            return {
                "calls": int(entry.get("calls", 0)),
                "rows": int(entry.get("rows", 0)),
                "estimated_cost_usd": round(float(entry.get("cost", 0.0)), 4),
            }

    def spent(self) -> float:
        return self.month()["estimated_cost_usd"]

    def remaining(self) -> Optional[float]:
        """Dollars left this month, or None when there is no cap."""
        if self.cap <= 0:
            return None
        return max(0.0, round(self.cap - self.spent(), 4))

    def rows_left(self) -> Optional[int]:
        """Rows left this month, or None when there is no row cap."""
        if self.row_cap <= 0:
            return None
        return max(0, self.row_cap - self.month()["rows"])

    def refusal(self, worst_case_cost: float, worst_case_rows: int = 0) -> Optional[str]:
        """Why a call that could cost this much is not allowed, or None if it is."""
        rows_left = self.rows_left()
        if rows_left is not None and worst_case_rows > rows_left:
            if rows_left <= 0:
                return (
                    f"This month's SpyFu allowance of {self.row_cap:,} rows is used up. "
                    "Nothing was sent. The owner can raise SPYFU_MONTHLY_ROW_LIMIT, or wait "
                    "for next month."
                )
            return (
                f"This call could return up to {worst_case_rows:,} rows, and only {rows_left:,} "
                f"of this month's {self.row_cap:,} are left. Nothing was sent. Ask for fewer "
                "rows, or have the owner raise SPYFU_MONTHLY_ROW_LIMIT."
            )
        left = self.remaining()
        if left is None or worst_case_cost <= left:
            return None
        if left <= 0:
            return (
                f"This month's SpyFu budget of ${self.cap:.2f} is used up "
                f"(about ${self.spent():.2f} spent through this server). Nothing was sent. "
                "The owner can raise SPYFU_MONTHLY_BUDGET_USD, or wait for next month."
            )
        return (
            f"This call could cost up to ${worst_case_cost:.2f}, and only about ${left:.2f} "
            f"of this month's ${self.cap:.2f} SpyFu budget is left. Nothing was sent. "
            "Ask for fewer rows, or have the owner raise SPYFU_MONTHLY_BUDGET_USD."
        )

    def record(self, rows: int, cost: float) -> None:
        with self._lock:
            self._refresh()
            entry = self._months.setdefault(month_key(), {"calls": 0, "rows": 0, "cost": 0.0})
            entry["calls"] = int(entry.get("calls", 0)) + 1
            entry["rows"] = int(entry.get("rows", 0)) + int(rows)
            entry["cost"] = round(float(entry.get("cost", 0.0)) + float(cost), 6)
            # Keep a year of history, no more.
            for old in sorted(self._months)[:-12]:
                del self._months[old]
            self._save()

    def status(self) -> Dict[str, object]:
        this_month = self.month()
        out: Dict[str, object] = {"month": month_key(), **this_month}
        if self.cap > 0:
            out["monthly_budget_usd"] = self.cap
            out["budget_left_usd"] = self.remaining()
        else:
            out["monthly_budget_usd"] = None
        if self.row_cap > 0:
            out["monthly_row_limit"] = self.row_cap
            out["rows_left"] = self.rows_left()
        return out
