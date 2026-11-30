import pytest

from nexent.maintenance import (
    ActionRisk, DeviceSnapshot, MaintenanceEngine, PerformanceProfile, Platform, Severity,
)


def snapshot(**overrides):
    values = dict(
        device_id="test-device", platform=Platform.ANDROID, os_version="Android test",
        collected_at_utc="2026-12-01T10:00:00Z",
        storage_total_bytes=1000, storage_free_bytes=100,
        memory_total_bytes=1000, memory_available_bytes=50,
        temperature_c=41.5, battery_percent=50, battery_health_percent=95,
        pending_updates=2, failed_update_count=0, reboot_required=False,
        network_rtt_ms=300, sample_window_seconds=60, source_ids=("local-diagnostic",),
    )
    values.update(overrides)
    return DeviceSnapshot(**values)


def test_assessment_detects_independent_health_conditions():
    plan = MaintenanceEngine().assess(snapshot())
    codes = {finding.code for finding in plan.findings}
    assert {"STORAGE_LOW", "MEMORY_PRESSURE", "THERMAL_ELEVATED", "UPDATES_PENDING", "NETWORK_LATENCY"} <= codes


def test_plan_never_authorizes_or_executes_operations():
    plan = MaintenanceEngine().assess(snapshot())
    assert plan.execution_authorized is False
    assert plan.status == "ASSESSMENT_ONLY"
    assert all(action.execution_state == "NOT_EXECUTED" for action in plan.actions)
    assert all(action.requires_user_approval for action in plan.actions)


def test_critical_temperature_and_battery_findings():
    plan = MaintenanceEngine().assess(snapshot(temperature_c=47, battery_percent=10, battery_health_percent=70))
    by_code = {finding.code: finding for finding in plan.findings}
    assert by_code["THERMAL_HIGH"].severity is Severity.CRITICAL
    assert "BATTERY_LOW" in by_code
    assert "BATTERY_DEGRADED" in by_code


def test_rejects_impossible_sensor_values():
    with pytest.raises(ValueError):
        snapshot(battery_percent=120)
    with pytest.raises(ValueError):
        snapshot(storage_total_bytes=100, storage_free_bytes=101)


def test_snapshot_fingerprint_and_plan_are_deterministic():
    engine = MaintenanceEngine()
    a = engine.assess(snapshot(), PerformanceProfile.PERFORMANCE)
    b = engine.assess(snapshot(), PerformanceProfile.PERFORMANCE)
    assert a.device_fingerprint == b.device_fingerprint
    assert a.plan_sha256 == b.plan_sha256


def test_missing_metrics_are_not_invented_or_reported_as_failures():
    plan = MaintenanceEngine().assess(snapshot(
        storage_total_bytes=None, storage_free_bytes=None,
        memory_total_bytes=None, memory_available_bytes=None,
        temperature_c=None, pending_updates=None, network_rtt_ms=None,
    ))
    codes = {finding.code for finding in plan.findings}
    assert "STORAGE_LOW" not in codes
    assert "THERMAL_HIGH" not in codes
    assert "UPDATES_PENDING" not in codes


def test_review_actions_are_read_only_or_explicitly_approval_gated():
    plan = MaintenanceEngine().assess(snapshot())
    assert all(a.risk in {ActionRisk.READ_ONLY, ActionRisk.REVERSIBLE} for a in plan.actions)
    assert all(a.requires_user_approval for a in plan.actions)
