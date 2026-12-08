"""Local progress file and solution cache (plain JSON, no database)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional


class Store:
    def __init__(self, home: Path):
        self.home = Path(home)
        for sub in ("cache", "drafts", "solutions", "profile"):
            (self.home / sub).mkdir(parents=True, exist_ok=True)
        self.path = self.home / "progress.json"
        self.data: Dict[str, Any] = {"exercises": {}}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def get_exercise(self, ex_id: str) -> Optional[dict]:
        return self.data["exercises"].get(ex_id)

    def all_exercises(self) -> Dict[str, dict]:
        return self.data["exercises"]

    def update_exercise(self, ex_id: str, **fields: Any) -> dict:
        entry = self.data["exercises"].setdefault(ex_id, {"status": "new", "attempts": 0})
        entry.update(fields)
        entry["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self._save()
        return entry

    def cache_get(self, key: str) -> Optional[dict]:
        p = self.home / "cache" / f"{key}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def cache_put(self, key: str, code: str, validated: bool, source: str) -> None:
        p = self.home / "cache" / f"{key}.json"
        p.write_text(
            json.dumps({"code": code, "validated": validated, "source": source}, indent=2),
            encoding="utf-8",
        )
