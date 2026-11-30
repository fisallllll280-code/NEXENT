"""Deterministic device-health assessment and non-destructive maintenance planning.

This module intentionally does not execute OS commands, delete files, kill
processes, install updates, alter settings, or claim that a device is repaired.
Platform adapters must separately collect consented facts and execute approved
operations behind an auditable, reversible policy boundary.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Iterable


class Platform(str, Enum):
    ANDROID = "android"
    WINDOWS = "windows"
    LINUX = "linux"
    MACOS = "macos"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ActionRisk(str, Enum):
    READ_ONLY = "read_only"
    REVERSIBLE = "reversible"
    DESTRUCTIVE = "destructive"
    PRIVILEGED = "privileged"


class PerformanceProfile(str, Enum):
    BALANCED = "balanced"
    PERFORMANCE = "performance"
    BATTERY = "battery"
    THERMAL = "thermal"
    STORAGE = "storage"


@dataclass(frozen=True)
class DeviceSnapshot:
    device_id: str
    platform: Platform
    os_version: str
    collected_at_utc: str
    battery_percent: float | None = None
    battery_health_percent: float | None = None
    temperature_c: float | None = None
    storage_total_bytes: int | None = None
    storage_free_bytes: int | None = None
    memory_total_bytes: int | None = None
    memory_available_bytes: int | None = None
    pending_updates: int | None = None
    failed_update_count: int | None = None
    reboot_required: bool | None = None
    network_rtt_ms: float | None = None
    sample_window_seconds: int = 0
    source_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.device_id.strip() or not self.os_version.strip() or not self.collected_at_utc.strip():
            raise ValueError("device identity, OS version and collection timestamp are required")
        if self.sample_window_seconds < 0:
            raise ValueError("sample_window_seconds cannot be negative")
        for name in ("battery_percent", "battery_health_percent"):
            value = getattr(self, name)
            if value is not None and not 0 <= value <= 100:
                raise ValueError(f"{name} must be between 0 and 100")
        for name in ("temperature_c", "network_rtt_ms"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} cannot be negative")
        for name in ("storage_total_bytes", "storage_free_bytes", "memory_total_bytes", "memory_available_bytes",
                     "pending_updates", "failed_update_count"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} cannot be negative")
        for total, free, label in (
            (self.storage_total_bytes, self.storage_free_bytes, "storage"),
            (self.memory_total_bytes, self.memory_available_bytes, "memory"),
        ):
            if total is not None and free is not None and free > total:
                raise ValueError(f"{label} available/free cannot exceed total")
        object.__setattr__(self, "source_ids", tuple(self.source_ids))

    @property
    def fingerprint(self) -> str:
        payload = asdict(self)
        payload["platform"] = self.platform.value
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    title: str
    detail: str
    evidence_fields: tuple[str, ...]
    recommendation: str
    proposed_action_id: str | None = None


@dataclass(frozen=True)
class ProposedAction:
    action_id: str
    title: str
    risk: ActionRisk
    requires_user_approval: bool
    reversible: bool
    execution_state: str = "NOT_EXECUTED"


@dataclass(frozen=True)
class MaintenancePlan:
    schema: str
    device_fingerprint: str
    findings: tuple[Finding, ...]
    actions: tuple[ProposedAction, ...]
    profile: PerformanceProfile
    execution_authorized: bool
    status: str
    plan_sha256: str


class MaintenanceEngine:
    """Create deterministic, evidence-linked plans; never perform maintenance."""

    def assess(
        self,
        snapshot: DeviceSnapshot,
        profile: PerformanceProfile = PerformanceProfile.BALANCED,
    ) -> MaintenancePlan:
        findings: list[Finding] = []
        actions: list[ProposedAction] = []

        def add(code: str, severity: Severity, title: str, detail: str,
                fields: Iterable[str], recommendation: str, action_id: str | None = None) -> None:
            findings.append(Finding(code, severity, title, detail, tuple(fields), recommendation, action_id))

        def action(action_id: str, title: str, risk: ActionRisk, reversible: bool) -> None:
            actions.append(ProposedAction(action_id, title, risk, True, reversible))

        if snapshot.storage_total_bytes and snapshot.storage_free_bytes is not None:
            used = 1 - snapshot.storage_free_bytes / snapshot.storage_total_bytes
            if used >= 0.95:
                add("STORAGE_CRITICAL", Severity.CRITICAL, "Storage critically low",
                    f"{used:.1%} of reported storage is occupied.",
                    ("storage_total_bytes", "storage_free_bytes"),
                    "Review large files and app caches; back up important data before any cleanup.",
                    "storage.review")
            elif used >= 0.85:
                add("STORAGE_LOW", Severity.HIGH, "Storage pressure detected",
                    f"{used:.1%} of reported storage is occupied.",
                    ("storage_total_bytes", "storage_free_bytes"),
                    "Identify large files and removable downloads; do not auto-delete user data.",
                    "storage.review")

        if snapshot.memory_total_bytes and snapshot.memory_available_bytes is not None:
            available = snapshot.memory_available_bytes / snapshot.memory_total_bytes
            if available < 0.10:
                add("MEMORY_PRESSURE", Severity.HIGH, "Low available memory",
                    f"Only {available:.1%} of reported memory is available.",
                    ("memory_total_bytes", "memory_available_bytes"),
                    "Inspect high-memory apps and workload; avoid force-stopping system processes.")

        if snapshot.temperature_c is not None:
            if snapshot.temperature_c >= 45:
                add("THERMAL_HIGH", Severity.CRITICAL, "High device temperature",
                    f"Reported temperature is {snapshot.temperature_c:.1f} °C.",
                    ("temperature_c",),
                    "Stop demanding workloads, disconnect heat-generating accessories and allow cooling. Do not override thermal protections.")
            elif snapshot.temperature_c >= 40:
                add("THERMAL_ELEVATED", Severity.HIGH, "Elevated device temperature",
                    f"Reported temperature is {snapshot.temperature_c:.1f} °C.",
                    ("temperature_c",),
                    "Reduce sustained workload and inspect ambient conditions and charging behaviour.")

        if snapshot.battery_health_percent is not None and snapshot.battery_health_percent < 80:
            add("BATTERY_DEGRADED", Severity.HIGH, "Battery health degraded",
                f"Reported battery health is {snapshot.battery_health_percent:.1f}%.",
                ("battery_health_percent",),
                "Compare with the manufacturer's diagnostic; consider qualified battery service.")

        if snapshot.battery_percent is not None and snapshot.battery_percent <= 15:
            add("BATTERY_LOW", Severity.MEDIUM, "Battery charge low",
                f"Battery charge is {snapshot.battery_percent:.1f}%.",
                ("battery_percent",),
                "Use battery-saving settings and avoid performance-intensive maintenance during low charge.")

        if snapshot.pending_updates is not None and snapshot.pending_updates > 0:
            add("UPDATES_PENDING", Severity.MEDIUM, "Updates are pending",
                f"{snapshot.pending_updates} update(s) were reported as pending.",
                ("pending_updates",),
                "Review update source, release notes, compatibility, backup and rollback path before installation.",
                "updates.review")

        if snapshot.failed_update_count is not None and snapshot.failed_update_count > 0:
            add("UPDATE_FAILURES", Severity.HIGH, "Previous update failures",
                f"{snapshot.failed_update_count} failed update(s) were reported.",
                ("failed_update_count",),
                "Inspect update logs and dependency state before retrying; do not enter an automatic retry loop.")

        if snapshot.reboot_required is True:
            add("REBOOT_PENDING", Severity.INFO, "Restart may be required",
                "The platform reports a pending restart.",
                ("reboot_required",),
                "Save work and schedule a user-approved restart window.", "system.restart.review")

        if snapshot.network_rtt_ms is not None and snapshot.network_rtt_ms >= 250:
            add("NETWORK_LATENCY", Severity.MEDIUM, "High network latency observed",
                f"Measured round-trip latency is {snapshot.network_rtt_ms:.1f} ms.",
                ("network_rtt_ms", "sample_window_seconds"),
                "Repeat measurements across a known endpoint and inspect Wi-Fi/mobile signal before changing network settings.")

        # Plans are proposals only. The only emitted actions are review tasks.
        for finding in findings:
            if finding.proposed_action_id == "storage.review":
                action("storage.review", "Review storage usage", ActionRisk.READ_ONLY, True)
            elif finding.proposed_action_id == "updates.review":
                action("updates.review", "Review available updates", ActionRisk.READ_ONLY, True)
            elif finding.proposed_action_id == "system.restart.review":
                action("system.restart.review", "Review restart requirement", ActionRisk.REVERSIBLE, True)

        body = {
            "schema": "nexent.device-maintenance-plan/v1",
            "device_fingerprint": snapshot.fingerprint,
            "findings": [
                {"code": f.code, "severity": f.severity.value, "title": f.title,
                 "detail": f.detail, "evidence_fields": list(f.evidence_fields),
                 "recommendation": f.recommendation, "proposed_action_id": f.proposed_action_id}
                for f in findings
            ],
            "actions": [
                {"action_id": a.action_id, "title": a.title, "risk": a.risk.value,
                 "requires_user_approval": a.requires_user_approval,
                 "reversible": a.reversible, "execution_state": a.execution_state}
                for a in actions
            ],
            "profile": profile.value,
            "execution_authorized": False,
            "status": "ASSESSMENT_ONLY",
        }
        raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return MaintenancePlan(
            schema=body["schema"], device_fingerprint=snapshot.fingerprint,
            findings=tuple(findings), actions=tuple(actions), profile=profile,
            execution_authorized=False, status="ASSESSMENT_ONLY", plan_sha256=digest,
        )
