"""Checkpoint cache so incomplete multi-step tasks resume from where they stopped."""

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

CACHE_TTL_S = 600.0  # 10 minutes


@dataclass(slots=True)
class TaskCheckpoint:
    goal: str
    completed_steps: list[str]
    attempts: int
    updated_at: float


class TaskCheckpointCache:
    """Stores incomplete task progress so continuation runs don't restart from scratch."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path or (Path(__file__).resolve().parents[2] / ".task_cache.json")
        self._store: dict[str, TaskCheckpoint] = {}
        self._load()

    @staticmethod
    def _key(goal: str) -> str:
        return hashlib.sha256(goal.strip().lower().encode("utf-8")).hexdigest()[:16]

    def get(self, goal: str) -> TaskCheckpoint | None:
        cp = self._store.get(self._key(goal))
        if cp is None:
            return None
        if (time.monotonic() - cp.updated_at) > CACHE_TTL_S and cp.updated_at < 1e9:
            self.clear(goal)
            return None
        return cp

    def save(self, goal: str, completed_steps: list[str], attempts: int) -> TaskCheckpoint:
        cp = TaskCheckpoint(
            goal=goal,
            completed_steps=completed_steps,
            attempts=attempts,
            updated_at=time.time(),
        )
        self._store[self._key(goal)] = cp
        self._persist()
        return cp

    def clear(self, goal: str) -> None:
        if self._store.pop(self._key(goal), None) is not None:
            self._persist()

    def _load(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            now = time.time()
            for key, item in raw.items():
                if (now - float(item.get("updated_at", 0))) <= CACHE_TTL_S:
                    self._store[key] = TaskCheckpoint(
                        goal=item["goal"],
                        completed_steps=list(item.get("completed_steps", [])),
                        attempts=int(item.get("attempts", 1)),
                        updated_at=float(item.get("updated_at", now)),
                    )
        except Exception:  # noqa: BLE001
            self._store.clear()

    def _persist(self) -> None:
        try:
            data = {k: asdict(v) for k, v in self._store.items()}
            self.cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
