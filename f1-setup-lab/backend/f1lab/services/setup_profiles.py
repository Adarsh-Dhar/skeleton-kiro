"""Per-car safe experimental ranges ("setup profiles").

A car's Setup_File declares the absolute range the simulator accepts for each parameter, but a legal
value is not necessarily a drivable racing setup. A profile narrows that range to the region approved
for experimentation::

    {
      "car_id": "sc-cavallo-360",
      "parameters": {
        "tyre_pressure_psi": {"safe_min": 21, "safe_max": 23},
        "suspension":         {"safe_min": 30,  "safe_max": 80}
      }
    }

Bounds are in the same app units the experiment factors use (see ``factor_mapping``). Profiles are
JSON files named ``<car>.json``. ``SetupProfiles`` reads the first match across its directories and
writes new profiles to the primary (persistent) directory only, so checked-in profiles under
``f1-setup-lab/config/setup_profiles/`` act as defaults while user-saved profiles live with the data.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ENV_DIR = "F1LAB_SETUP_PROFILES_DIR"


def repo_profiles_dir() -> Path:
    """The checked-in profile directory of this checkout (``f1-setup-lab/config/setup_profiles``)."""
    return Path(__file__).resolve().parents[3] / "config" / "setup_profiles"


class SetupProfiles:
    """Load and store per-car safe ranges. ``directories`` are searched in order for reads;
    ``directory`` (the first entry) is the only place writes go."""

    def __init__(self, directory: Path | str | None = None, fallback: tuple[Path | str, ...] = ()) -> None:
        env = os.environ.get(ENV_DIR, "").strip()
        primary = Path(directory or env or repo_profiles_dir())
        self.directories = (primary, *(Path(d) for d in fallback))

    @property
    def directory(self) -> Path:
        return self.directories[0]

    def path_for(self, car: str, directory: Path | None = None) -> Path:
        return (directory or self.directory) / f"{car}.json"

    def load(self, car: str) -> dict[str, tuple[float, float]] | None:
        """``{factor: (safe_min, safe_max)}`` in app units, or ``None`` when no profile exists.

        Raises ``ValueError`` when a profile file exists but is malformed; a broken profile must not
        silently widen the experimental range back to the simulator limits."""
        for directory in self.directories:
            path = self.path_for(car, directory)
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"setup profile {path} cannot be read: {exc}") from exc
            params = data.get("parameters") if isinstance(data, dict) else None
            if not isinstance(params, dict):
                raise ValueError(f"setup profile {path} has no 'parameters' object")
            out: dict[str, tuple[float, float]] = {}
            for name, entry in params.items():
                if not isinstance(entry, dict):
                    raise ValueError(f"setup profile {path}: '{name}' must be an object with safe_min/safe_max")
                try:
                    lo, hi = float(entry["safe_min"]), float(entry["safe_max"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"setup profile {path}: '{name}' needs numeric safe_min and safe_max") from exc
                if not (lo < hi):
                    raise ValueError(f"setup profile {path}: '{name}' safe_min must be below safe_max")
                out[str(name)] = (lo, hi)
            return out
        return None

    def bounds(self, car: str, factor: str) -> tuple[float, float] | None:
        profile = self.load(car)
        return profile.get(factor) if profile else None

    def save(self, car: str, parameters: dict[str, dict[str, float]]) -> Path:
        """Write ``{car_id, parameters}`` to the primary directory, creating it if needed."""
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path_for(car)
        body = {"car_id": car, "parameters": {name: {"safe_min": float(v["safe_min"]), "safe_max": float(v["safe_max"])}
                                              for name, v in parameters.items()}}
        path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
        return path
