"""
Plant Intelligence Agent — Pluggable Continual Adapter System (System Design 2.0.0).

Primary active edge-cloud decision architecture replacing legacy v1
(`cloud_trigger`, `cloud_gate`, `cloud_strategy`, `runner`).
"""
from .archive_incubator import ArchivedProblemCase, NewProblemArchive
from .care_advisor import BotanicalKnowledgeRetriever, CareAdvice, CareAdvisor, PlantCareProfile
from .cloud_tools import BOTANICAL_PRIOR_DB, CloudToolbox, InspectionTicket
from .policy_config import CarePolicyLayer, HardwareGuardrails, UnifiedPolicyManager
from .registry import KNOWN_PLUGIN_TYPES, PluginRecord, PluginRegistry
from .rulers import (
    BotanicalPrior,
    BotanicalPriorRuler,
    HumanReceipt,
    RootCauseReceiptRuler,
    RulerVerdict,
    SoilVisionCostRuler,
    VisionV1Record,
)
from .runtime_v2 import EdgeInferenceSignal, PluggableAgentRuntimeV2
from .shadow_gate import GateDimensionResult, ShadowGateReport, ShadowGateV2, compute_prob_metrics
from .versioning import SemVer, format_artifact_name, validate_data_snapshot

SYSTEM_DESIGN_VERSION = "2.0.0"

__all__ = [
    "SYSTEM_DESIGN_VERSION",
    "ArchivedProblemCase",
    "BOTANICAL_PRIOR_DB",
    "BotanicalKnowledgeRetriever",
    "BotanicalPrior",
    "BotanicalPriorRuler",
    "CareAdvice",
    "CareAdvisor",
    "CarePolicyLayer",
    "CloudToolbox",
    "EdgeInferenceSignal",
    "GateDimensionResult",
    "HardwareGuardrails",
    "HumanReceipt",
    "InspectionTicket",
    "KNOWN_PLUGIN_TYPES",
    "NewProblemArchive",
    "PlantCareProfile",
    "PluginRecord",
    "PluginRegistry",
    "PluggableAgentRuntimeV2",
    "RootCauseReceiptRuler",
    "RulerVerdict",
    "SemVer",
    "ShadowGateReport",
    "ShadowGateV2",
    "SoilVisionCostRuler",
    "UnifiedPolicyManager",
    "VisionV1Record",
    "compute_prob_metrics",
    "format_artifact_name",
    "validate_data_snapshot",
]
