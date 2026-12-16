"""
System Design Semantic Versioning (x.y.z) decoupled from data snapshots (YYYYMMDD).

Rules:
  - x.y.z versions the OVERALL SYSTEM DESIGN (control boundary, adapter architecture,
    evaluation rulers, cloud toolbox, and continual learning loop) — NOT individual adapter weights.
  - x (major): overall system architecture paradigm shift (e.g. 1.x -> 2.0.0 full multimodal system).
  - y (minor): new system-level module or capability on the same architecture.
  - z (patch): parameter tuning, bug fixes, minor boundary adjustments.
  - Routine retraining with new data NEVER bumps x.y.z; it only updates `data_snapshot` (YYYYMMDD).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
SNAPSHOT_RE = re.compile(r"^\d{8}$")


@dataclass(frozen=True, order=True)
class SemVer:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, raw: str) -> "SemVer":
        m = SEMVER_RE.match(raw.strip())
        if not m:
            raise ValueError(f"Invalid version '{raw}'. Expected strict x.y.z (e.g. 2.0.0).")
        return cls(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    def bump(self, change_type: str) -> "SemVer":
        """Bump version ONLY for design/code changes, never for routine data retrains."""
        if change_type == "major":
            return SemVer(self.major + 1, 0, 0)
        if change_type == "minor":
            return SemVer(self.major, self.minor + 1, 0)
        if change_type == "patch":
            return SemVer(self.major, self.minor, self.patch + 1)
        if change_type == "data_only":
            return self
        raise ValueError(f"Unsupported change_type '{change_type}'. Use major/minor/patch/data_only.")


def validate_data_snapshot(snapshot: str) -> str:
    s = snapshot.strip()
    if not SNAPSHOT_RE.match(s):
        raise ValueError(f"Invalid data_snapshot '{snapshot}'. Expected YYYYMMDD (e.g. 20261215).")
    return s


def format_artifact_name(plant_id: str, plugin_id: str, version: SemVer, data_snapshot: str, ext: str = "gguf") -> str:
    """Canonical artifact filename: <plant_id>_<plugin_id>_<x.y.z>_<YYYYMMDD>.<ext>."""
    snap = validate_data_snapshot(data_snapshot)
    return f"{plant_id}_{plugin_id}_{version}_{snap}.{ext}"
