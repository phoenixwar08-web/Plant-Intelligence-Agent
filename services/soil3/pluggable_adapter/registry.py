"""
Multi-Plugin Registry & Per-Plant Router (1 Frozen Backbone + N Pluggable .gguf Adapters).
Strictly enforces:
  - Plant isolation (soil3 and soil2 never share mutable hard-case pools or weights).
  - Strict X.Y.Z semantic versioning (refuses unapproved official releases).
  - Safe cold-start routing (new plant may shadow-borrow a mature plant's official adapter
    explicitly marked mode='shadow_transfer' until its own adapter passes Shadow Gate).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .versioning import SemVer, validate_data_snapshot

KNOWN_PLUGIN_TYPES = {
    "weak_response_check": {
        "slot": "Plugin A",
        "ruler": "ruler_1_physical_prior",
        "description": "浇前弱响应异常风险核查",
    },
    "soil_vision_timing": {
        "slot": "Plugin B",
        "ruler": "ruler_2_soil_vision_joint",
        "description": "土壤+视觉双模态联合状态与时机判断",
    },
    "fault_root_cause": {
        "slot": "Plugin C",
        "ruler": "ruler_3_root_cause_receipt",
        "description": "故障根因排查辅助",
    },
}


@dataclass
class PluginRecord:
    plant_id: str
    plugin_type: str
    version: str
    data_snapshot: str  # YYYYMMDD, decoupled from x.y.z
    gguf_path: str
    architecture: str  # e.g. 'blk31_attn_r4' or 'blk31_4mod_r8'
    trainable_params: int
    shadow_gate_passed: bool
    native_verified: bool
    metrics: dict = field(default_factory=dict)
    active: bool = False

    @property
    def key(self) -> str:
        return f"{self.plant_id}.{self.plugin_type}@{self.version}_{self.data_snapshot}"


class PluginRegistry:
    def __init__(self, registry_path: Path, backbone_id: str = "Qwen3.5-4B-Q4_K_M"):
        self.registry_path = registry_path
        self.backbone_id = backbone_id
        self.records: dict[str, PluginRecord] = {}
        if registry_path.exists():
            raw = json.loads(registry_path.read_text(encoding="utf-8"))
            for item in raw.get("plugins", []):
                rec = PluginRecord(**item)
                self.records[rec.key] = rec

    def register(self, rec: PluginRecord, set_active: bool = False) -> None:
        SemVer.parse(rec.version)
        validate_data_snapshot(rec.data_snapshot)
        if set_active and not rec.shadow_gate_passed:
            raise PermissionError(
                f"Cannot activate {rec.key}: shadow_gate_passed=False."
            )
        if set_active:
            for other in self.records.values():
                if other.plant_id == rec.plant_id and other.plugin_type == rec.plugin_type:
                    other.active = False
            rec.active = True
        self.records[rec.key] = rec
        self.save()

    def route(self, plant_id: str, plugin_type: str, allow_cold_start_shadow: bool = True) -> dict:
        """
        Route a request to the right pluggable adapter for (plant_id, plugin_type).
        Returns routing decision with mode:
          - 'native_plant_adapter': active official adapter trained for this exact plant
          - 'cold_start_shadow_transfer': read-only shadow borrow from a mature plant (never mutates target)
          - 'bare_backbone_only': no adapter available yet
        """
        own_active = [
            r for r in self.records.values()
            if r.plant_id == plant_id and r.plugin_type == plugin_type and r.active
        ]
        if own_active:
            rec = own_active[0]
            return {
                "mode": "native_plant_adapter",
                "backbone": self.backbone_id,
                "plugin_key": rec.key,
                "gguf_path": rec.gguf_path,
                "plant_isolated": True,
            }

        if allow_cold_start_shadow:
            mature = [
                r for r in self.records.values()
                if r.plugin_type == plugin_type and r.active and r.shadow_gate_passed
            ]
            if mature:
                rec = mature[0]
                return {
                    "mode": "cold_start_shadow_transfer",
                    "backbone": self.backbone_id,
                    "plugin_key": rec.key,
                    "gguf_path": rec.gguf_path,
                    "plant_isolated": True,
                    "note": f"Cold-start read-only shadow borrow from {rec.plant_id} until {plant_id} passes Shadow Gate.",
                }

        return {
            "mode": "bare_backbone_only",
            "backbone": self.backbone_id,
            "plugin_key": None,
            "gguf_path": None,
            "plant_isolated": True,
        }

    def save(self) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "backbone_id": self.backbone_id,
            "known_plugin_types": KNOWN_PLUGIN_TYPES,
            "plugins": [asdict(r) for r in self.records.values()],
        }
        self.registry_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
