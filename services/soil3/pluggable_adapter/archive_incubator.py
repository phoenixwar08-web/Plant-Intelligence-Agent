"""
Unresolved New-Problem Archive & Auto-Incubation Engine.
When an existing plugin still fails or encounters an out-of-scope failure:
  1. If the problem belongs to a known plugin type -> routes to that plant's hard-case pool
     (for warm-start EWC continual evolution).
  2. If the problem is OUTSIDE existing plugins (e.g. soil-vs-vision probe drift conflict)
     -> stores into per-plant New-Problem Archive clustered by problem_cluster.
  3. Once a cluster accumulates >= min_cases (default 20) quality-gated cases AND has an
     assigned evaluation ruler -> automatically emits a Plugin N Incubation Spec (0.1.0-rc.1)!
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .registry import KNOWN_PLUGIN_TYPES
from .rulers import RulerVerdict


@dataclass
class ArchivedProblemCase:
    case_id: str
    plant_id: str
    timestamp: str
    problem_cluster: str
    ruler_name: str
    cost: float
    flags: list[str]
    quality_gate_passed: bool
    summary: dict = field(default_factory=dict)


class NewProblemArchive:
    def __init__(self, archive_path: Path, incubation_threshold: int = 20):
        self.archive_path = archive_path
        self.incubation_threshold = incubation_threshold
        self.hard_case_queues: dict[str, list[dict]] = {}
        self.new_problem_clusters: dict[str, list[dict]] = {}
        self.incubation_specs: list[dict] = []
        if archive_path.exists():
            raw = json.loads(archive_path.read_text(encoding="utf-8"))
            self.hard_case_queues = raw.get("hard_case_queues", {})
            self.new_problem_clusters = raw.get("new_problem_clusters", {})
            self.incubation_specs = raw.get("incubation_specs", [])

    def ingest(
        self,
        *,
        case_id: str,
        plant_id: str,
        timestamp: str,
        verdict: RulerVerdict,
        quality_gate_passed: bool,
        summary: dict,
    ) -> dict:
        if not verdict.needs_hard_case_capture:
            return {"action": "skipped_no_capture_needed"}
        if not quality_gate_passed:
            return {"action": "quarantined_failed_quality_gate"}

        cluster = verdict.suggested_problem_cluster or "unclassified_problem"
        entry = ArchivedProblemCase(
            case_id=case_id,
            plant_id=plant_id,
            timestamp=timestamp,
            problem_cluster=cluster,
            ruler_name=verdict.ruler_name,
            cost=verdict.cost,
            flags=list(verdict.flags),
            quality_gate_passed=True,
            summary=summary,
        )
        key = f"{plant_id}.{cluster}"

        # Known plugin type -> route to continual EWC hard-case pool
        if cluster in KNOWN_PLUGIN_TYPES:
            bucket = self.hard_case_queues.setdefault(key, [])
            if not any(x["case_id"] == case_id for x in bucket):
                bucket.append(asdict(entry))
            self.save()
            return {"action": "routed_to_existing_plugin_hard_pool", "pool_key": key, "pool_size": len(bucket)}

        # Out-of-scope new problem -> archive & check auto-incubation threshold
        bucket = self.new_problem_clusters.setdefault(key, [])
        if not any(x["case_id"] == case_id for x in bucket):
            bucket.append(asdict(entry))

        incubated = None
        if len(bucket) >= self.incubation_threshold and not any(s["cluster_key"] == key for s in self.incubation_specs):
            incubated = {
                "cluster_key": key,
                "plant_id": plant_id,
                "proposed_plugin_type": cluster,
                "system_version": "2.0.0",  # system design version, not a per-plugin version
                "assigned_ruler": verdict.ruler_name,
                "admitted_cases": len(bucket),
                "recommended_architecture": "blk31_4mod_r8",
                "status": "ready_for_offline_training",
            }
            self.incubation_specs.append(incubated)

        self.save()
        return {
            "action": "incubated_new_plugin_spec" if incubated else "archived_new_problem",
            "cluster_key": key,
            "cluster_size": len(bucket),
            "threshold": self.incubation_threshold,
            "incubation_spec": incubated,
        }

    def save(self) -> None:
        self.archive_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "incubation_threshold": self.incubation_threshold,
            "hard_case_queues": self.hard_case_queues,
            "new_problem_clusters": self.new_problem_clusters,
            "incubation_specs": self.incubation_specs,
        }
        self.archive_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
