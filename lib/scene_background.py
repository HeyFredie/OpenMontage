"""Minimal scene-background seam (Phase 3B1): local stills only.

A SceneBackground names where a scene's backdrop comes from. Today exactly
one kind exists — a still image already on this machine — and resolving it
is free and offline.

Future variants (local video, stock or generated providers) plug in as new
``kind`` values WITHOUT replacing the parallax/still pipeline. A provider
variant MUST, before it returns a resolved local asset:

1. expose an ``estimate_cost()`` for the request,
2. declare a defensible ``max_cost_usd()`` upper bound, and
3. pass the daily budget gate (lib/budget_gate.reserve) and first-paid-use
   approval, exactly like every paid BaseTool call.

None of that is implemented here — this module stays free and local by
design. No fetching, discovery, credentials, or provider interfaces.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

STILL_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


class SceneBackgroundError(ValueError):
    """Unusable scene background."""


@dataclass(frozen=True)
class SceneBackground:
    kind: str
    path: Path

    @classmethod
    def local_still(cls, path: Path | str) -> "SceneBackground":
        path = Path(path)
        if path.suffix.lower() not in STILL_SUFFIXES:
            raise SceneBackgroundError(f"Not a supported still image: {path}")
        if not path.exists():
            raise SceneBackgroundError(f"Still image not found: {path}")
        return cls(kind="local_still", path=path)

    def resolve(self) -> Path:
        if self.kind != "local_still":
            raise SceneBackgroundError(f"Unsupported kind {self.kind!r} in Phase 3B1.")
        return self.path
