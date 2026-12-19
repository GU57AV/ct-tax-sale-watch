"""JSON state files kept in data/ and committed by the workflow (diff-friendly history)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

PERSONAL_KEYS = ("personal",)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, data_dir: Path, store_personal: bool = False):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.store_personal = store_personal
        self.properties: dict[str, dict] = self._load("properties.json", {})
        self.town_docs: dict[str, dict] = self._load("town_docs.json", {})
        self.health: dict[str, dict] = self._load("health.json", {})
        self.meta: dict = self._load("meta.json", {})
        self.new_events: list[dict] = []

    def _load(self, name, default):
        p = self.dir / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return default

    def _dump(self, name, obj):
        (self.dir / name).write_text(json.dumps(obj, indent=1, sort_keys=True, default=str) + "\n",
                                     encoding="utf-8")

    def event(self, key: str, kind: str, detail: str = "") -> None:
        self.new_events.append({"ts": now_iso(), "key": key, "kind": kind, "detail": detail})

    def save(self) -> None:
        props = self.properties
        if not self.store_personal:
            props = {k: {kk: vv for kk, vv in v.items() if kk not in PERSONAL_KEYS} for k, v in props.items()}
        self._dump("properties.json", props)
        self._dump("town_docs.json", self.town_docs)
        self._dump("health.json", self.health)
        self.meta["last_run"] = now_iso()
        self._dump("meta.json", self.meta)
        if self.new_events:
            with open(self.dir / "events.jsonl", "a", encoding="utf-8") as f:
                for e in self.new_events:
                    f.write(json.dumps(e, sort_keys=True) + "\n")
