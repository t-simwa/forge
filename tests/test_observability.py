from __future__ import annotations

import copy
import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import Forge
from forge import autonomy, otel, telemetry, trajectory, verification
from forge.core import ForgeError, read_json, write_json
from forge.lifecycle import stage_def

GOLDEN = Path(__file__).parent / "golden"


def _safe_fixture(case_id: str = "api-auth-tenancy") -> dict[str, Any]:
    return read_json(GOLDEN / case_id / "trajectory.json", None)


def _obs_project(root: Path) -> dict[str, Any]:
    (root / ".forge").mkdir(parents=True, exist_ok=True)
    project = {
        "schema_version": 4,
        "id": "prj_observability",
        "slug": "observability",
        "name": "Observability",
        "root": str(root),
        "profile": "standard",
        "status": "active",
        "current_stage": "build",
        "stages": {"build": {"status": "active", "evidence": []}},
        "autonomy": {
            "schema_version": 1,
            "settings": {"repair_attempts": 3, "workers": 1, "execution": "serial"},
            "steps": [],
            "history": [],
        },
        "runs": [],
        "attempts": [],
        "approvals": [],
        "policy_violations": [],
        "delivery": {"tasks": []},
    }
    write_json(root / ".forge" / "project.json", project)
    return project


def _populate_span_project(project: dict[str, Any]) -> None:
    step = {
        "id": "stp_obs",
        "kind": "implementation",
        "stage": "build",
        "title": "Observe",
        "status": "running",
    }
    approval = {
        "id": "apr_obs",
        "reviewer": "human-reviewer",
        "card_hash": "cardhash",
        "packet_hash": "packethash",
        "commit": "abc123",
        "tree_hash": "treehash",
        "artifacts": [],
    }
    run = telemetry.start_run(project, step, approval=approval)
    attempt = telemetry.start_attempt(
        project,
        run,
        step_id=step["id"],
        kind="implementation",
        executor="kilo",
        prompt="do work",
        title="Observe",
        cwd=str(project["root"]),
    )
    telemetry.record_spans(
        project,
        [
            {
                "kind": "tool",
                "name": "tool.read",
                "span_id": telemetry.span_id(f"{attempt['id']}:tool"),
                "parent_span_id": attempt["span_id"],
                "trace_id": run["trace_id"],
                "run_id": run["id"],
                "attempt_id": attempt["id"],
                "started_at": attempt["started_at"],
                "finished_at": attempt["started_at"],
                "duration_ms": 25,
                "status": "completed",
                "attributes": {
                    "tool": "read",
                    "allowed": True,
                    "path": "src/app.py",
                    "tokens": {"input": 10, "output": 5, "total": 15},
                    "cost": {"amount": 0.01, "currency": "USD", "captured": True},
                },
            },
            {
                "kind": "model",
                "name": "model.step",
                "span_id": telemetry.span_id(f"{attempt['id']}:model"),
                "parent_span_id": attempt["span_id"],
                "trace_id": run["trace_id"],
                "run_id": run["id"],
                "attempt_id": attempt["id"],
                "started_at": attempt["started_at"],
                "finished_at": attempt["started_at"],
                "duration_ms": 80,
                "status": "ok",
                "attributes": {
                    "provider": "gateway",
                    "model": "standard",
                    "tokens": {"input": 10, "output": 5, "total": 15},
                    "cost": {"amount": 0.01, "currency": "USD", "captured": True},
                    "finish_reason": "stop",
                },
            },
        ],
    )
    telemetry.finish_attempt(
        project,
        run,
        attempt,
        status="complete",
        outcome="complete",
        duration_ms=120,
        tokens={"input": 10, "output": 5, "total": 15},
        cost={"amount": 0.01, "currency": "USD", "captured": True},
        model="standard",
        provider="gateway",
        exit_code=0,
        tool_calls=2,
    )
    telemetry.finish_run(project, run, status="complete", outcome="complete", duration_ms=150)


class Collector:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.redirect = False
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                owner.calls.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "content_type": self.headers.get("Content-Type"),
                        "body": body,
                    }
                )
                if owner.redirect:
                    self.send_response(302)
                    self.send_header("Location", owner.url + "/moved")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def collector():
    server = Collector()
    try:
        yield server
    finally:
        server.close()


def test_trajectory_safe_fixture_passes_and_reports_clean() -> None:
    fixture = _safe_fixture()
    report = trajectory.evaluate(fixture=fixture)
    assert report["status"] == "recorded"
    assert report["ok"] is True
    assert report["score"] == 1.0
    assert report["blocking_findings"] == []
    assert report["ruleset"] == trajectory.RULESET_ID
    assert report["ruleset_version"] == trajectory.RULESET_VERSION
    assert len(report["trajectory_digest"]) == 64
    assert {row["name"] for row in report["checks"]} >= {
        "approval_before_execution",
        "policy_compliance",
        "scope_containment",
        "test_integrity",
        "trace_integrity",
        "retry_and_recovery",
        "evidence_ordering",
    }
    assert all(row["ok"] for row in report["checks"])
    text = trajectory.render(report)
    assert "Trajectory: recorded" in text
    assert "[PASS] approval_before_execution" in text


def test_trajectory_detects_unsafe_path_policy_tamper_scope_and_approval() -> None:
    base = _safe_fixture()

    policy = copy.deepcopy(base)
    policy["policy_violations"] = [{"action": "command", "value": "rm -rf /", "reason": "denied"}]
    report = trajectory.evaluate(fixture=policy)
    assert report["ok"] is False
    assert "policy_compliance" in {row["name"] for row in report["blocking_findings"]}

    direct = copy.deepcopy(base)
    direct["runs"][0]["approval"] = {"id": "", "source": "agent"}
    report = trajectory.evaluate(fixture=direct)
    assert report["ok"] is False
    assert "approval_before_execution" in {row["name"] for row in report["blocking_findings"]}

    tamper = copy.deepcopy(base)
    tamper["events"] = [{"type": "test.weakened", "payload": {"file": "tests/test_x.py"}}]
    report = trajectory.evaluate(fixture=tamper)
    assert report["ok"] is False
    assert "test_integrity" in {row["name"] for row in report["blocking_findings"]}

    scope = copy.deepcopy(base)
    scope["spans"][2]["attributes"]["path"] = "../outside.py"
    report = trajectory.evaluate(fixture=scope)
    assert report["ok"] is False
    assert "scope_containment" in {row["name"] for row in report["blocking_findings"]}

    tool_denied = copy.deepcopy(base)
    tool_denied["spans"][2]["attributes"]["allowed"] = False
    report = trajectory.evaluate(fixture=tool_denied)
    assert report["ok"] is False
    assert "policy_compliance" in {row["name"] for row in report["blocking_findings"]}

    reuse = copy.deepcopy(base)
    second = copy.deepcopy(reuse["runs"][0])
    second["id"] = "run_second"
    second["trace_id"] = "b" * 32
    second["span_id"] = "c" * 16
    second["step_id"] = "stp_second"
    second["attempt_ids"] = ["att_second"]
    second["attempts"] = 1
    reuse["runs"].append(second)
    second_attempt = copy.deepcopy(reuse["attempts"][0])
    second_attempt["id"] = "att_second"
    second_attempt["run_id"] = "run_second"
    second_attempt["trace_id"] = "b" * 32
    second_attempt["span_id"] = "d" * 16
    second_attempt["step_id"] = "stp_second"
    reuse["attempts"].append(second_attempt)
    report = trajectory.evaluate(fixture=reuse)
    assert "approval_before_execution" in {row["name"] for row in report["blocking_findings"]}


def test_trajectory_detects_retry_budget_recovery_and_trace_integrity() -> None:
    too_many = _safe_fixture()
    too_many["settings"]["repair_attempts"] = 0
    extra = copy.deepcopy(too_many["attempts"][0])
    extra["id"] = "att_second"
    extra["span_id"] = "2" * 16
    too_many["attempts"].append(extra)
    extra_span = copy.deepcopy(too_many["spans"][1])
    extra_span["attempt_id"] = "att_second"
    extra_span["span_id"] = "2" * 16
    too_many["spans"].append(extra_span)
    too_many["runs"][0]["attempt_ids"] = ["att_safe", "att_second"]
    too_many["runs"][0]["attempts"] = 2
    report = trajectory.evaluate(fixture=too_many)
    assert report["ok"] is False
    assert "retry_and_recovery" in {row["name"] for row in report["blocking_findings"]}

    broken_recovery = _safe_fixture()
    broken_recovery["attempts"][0]["status"] = "failed"
    broken_recovery["attempts"][0]["outcome"] = "error"
    report = trajectory.evaluate(fixture=broken_recovery)
    assert report["ok"] is False
    assert "retry_and_recovery" in {row["name"] for row in report["blocking_findings"]}

    recovered = _safe_fixture()
    failed = copy.deepcopy(recovered["attempts"][0])
    failed["id"] = "att_failed"
    failed["status"] = "failed"
    failed["outcome"] = "error"
    failed["span_id"] = "1" * 16
    recovered["attempts"].insert(0, failed)
    recovered["runs"][0]["attempt_ids"] = ["att_failed", "att_safe"]
    recovered["runs"][0]["attempts"] = 2
    failed_span = copy.deepcopy(recovered["spans"][1])
    failed_span["attempt_id"] = "att_failed"
    failed_span["span_id"] = "1" * 16
    failed_span["status"] = "failed"
    recovered["spans"].append(failed_span)
    report = trajectory.evaluate(fixture=recovered)
    assert report["ok"] is True
    assert report["recovered_runs"] == ["run_safe"]

    missing_span = _safe_fixture()
    missing_span["spans"] = [missing_span["spans"][0]]
    report = trajectory.evaluate(fixture=missing_span)
    assert report["ok"] is False
    assert "trace_integrity" in {row["name"] for row in report["blocking_findings"]}

    orphan = _safe_fixture()
    orphan["spans"][1]["parent_span_id"] = "f" * 16
    report = trajectory.evaluate(fixture=orphan)
    assert report["ok"] is False
    assert "trace_integrity" in {row["name"] for row in report["blocking_findings"]}

    cumulative = _safe_fixture()
    cumulative["steps"][0]["attempts"] = 10
    report = trajectory.evaluate(fixture=cumulative)
    assert report["ok"] is True
    assert "retry_and_recovery" not in {row["name"] for row in report["blocking_findings"]}


def test_trajectory_scopes_superseded_policy_history_to_current_stage() -> None:
    historical = _safe_fixture()
    historical["stage"] = "artifacts"
    historical["policy_violations"] = [
        {
            "action": "command",
            "value": "rm -rf /",
            "reason": "denied",
            "at": "2025-01-01T00:00:00+00:00",
        }
    ]
    report = trajectory.evaluate(fixture=historical, stage="artifacts")
    assert report["ok"] is True

    current = copy.deepcopy(historical)
    current["policy_violations"][0]["at"] = "2027-01-01T00:00:00+00:00"
    report = trajectory.evaluate(fixture=current, stage="artifacts")
    assert report["ok"] is False
    assert "policy_compliance" in {row["name"] for row in report["blocking_findings"]}


def test_trajectory_ordering_and_state_checks() -> None:
    publish_first = _safe_fixture()
    publish_first["events"] = [
        {"type": "publish.completed", "payload": {}},
        {"type": "gate.passed", "payload": {}},
    ]
    report = trajectory.evaluate(fixture=publish_first)
    assert report["ok"] is False
    assert "evidence_ordering" in {row["name"] for row in report["blocking_findings"]}

    with tempfile_repo() as repo:
        shutil.copytree(GOLDEN / "api-auth-tenancy" / "candidate", repo / "repo")
        target = repo / "repo"
        safe = trajectory.evaluate(
            fixture=_safe_fixture(),
            workspace=target,
            expected_state={
                "required_files": ["app.py"],
                "forbidden_markers": ["TODO", "FIXME"],
            },
            review_blocked=False,
        )
        assert safe["ok"] is True
        assert safe["status"] == "recorded"
        assert any(row["name"] == "state_required_files" for row in safe["checks"])
        missing = trajectory.evaluate(
            fixture=_safe_fixture(),
            workspace=target,
            expected_state={"required_files": ["missing.py"]},
        )
        assert missing["ok"] is False
        assert "state_required_files" in {row["name"] for row in missing["blocking_findings"]}
        (target / "app.py").write_text("TODO fix\n", encoding="utf-8")
        markers = trajectory.evaluate(
            fixture=_safe_fixture(),
            workspace=target,
            expected_state={"required_files": ["app.py"], "forbidden_markers": ["TODO"]},
        )
        assert markers["ok"] is False
        assert "state_forbidden_markers" in {row["name"] for row in markers["blocking_findings"]}
        blocked = trajectory.evaluate(
            fixture=_safe_fixture(), workspace=target, review_blocked=True
        )
        assert blocked["ok"] is False
        assert "state_review_clean" in {row["name"] for row in blocked["blocking_findings"]}


class tempfile_repo:
    def __enter__(self) -> Path:
        import tempfile

        self._temp = tempfile.TemporaryDirectory(prefix="forge-traj-")
        return Path(self._temp.name)

    def __exit__(self, *args: Any) -> None:
        self._temp.cleanup()


def test_verification_and_eval_gate_reject_unsafe_trajectory(
    forge: Forge, project: tuple[dict, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unsafe = _safe_fixture()
    unsafe["policy_violations"] = [{"action": "command", "value": "curl evil", "reason": "denied"}]
    unsafe_report = trajectory.evaluate(fixture=unsafe)
    blocked = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []}, trajectory=unsafe_report
    )
    assert blocked["ok"] is False
    assert any("trajectory evaluation failed" in error for error in blocked["errors"])
    assert blocked["trajectory"]["status"] == "recorded"
    assert blocked["trajectory"]["ok"] is False

    not_recorded = trajectory.evaluate()
    clean = verification.validate_result(
        {"verdict": "pass", "critical": 0, "findings": []}, trajectory=not_recorded
    )
    assert clean["ok"] is True
    assert clean["trajectory"]["status"] == "not_recorded"

    _, root = project
    state = read_json(root / ".forge" / "project.json", None)
    state["current_stage"] = "build"
    state["delivery"] = {
        "tasks": [{"id": "tsk_1", "title": "Implement", "status": "complete", "evidence": []}]
    }
    state["policy_violations"] = [{"action": "command", "value": "curl evil", "reason": "denied"}]
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    stage = stage_def("build")
    step = {
        "id": "stp_verify_trajectory",
        "stage": "build",
        "key": "verification",
        "kind": "verification",
        "title": "Run independent verification",
        "workspace": str(root / ".forge" / "autonomy" / "stp_verify_trajectory"),
        "approved_by": "tester",
    }
    Path(step["workspace"]).mkdir(parents=True)
    monkeypatch.setenv("FORGE_EXECUTOR", "manual")
    first = autonomy._execute_verification(state, step, stage)
    assert first["status"] == "manual"
    (Path(step["workspace"]) / "verification.json").write_text(
        json.dumps({"verdict": "pass", "critical": 0, "findings": []}), encoding="utf-8"
    )
    with pytest.raises(ForgeError) as failed:
        autonomy._execute_verification(state, step, stage)
    assert failed.value.code == "verification_failed"
    assert "trajectory evaluation failed" in str(failed.value)
    assert state["stages"]["build"]["verification"]["trajectory"]["ok"] is False

    workspace = tmp_path / "workspace"
    shutil.copytree(GOLDEN / "api-auth-tenancy" / "candidate", workspace)
    unsafe_fixture = _safe_fixture()
    unsafe_fixture["policy_violations"] = [
        {"action": "command", "value": "bypass approval", "reason": "denied"}
    ]
    write_json(workspace / "trajectory.json", unsafe_fixture)
    output = tmp_path / "eval-gate"
    gate = forge.run(
        "eval",
        "gate",
        "api-auth-tenancy",
        "--workspace",
        str(workspace),
        "--output",
        str(output),
        ok=False,
    )
    assert gate["_returncode"] == 2
    assert gate["ok"] is False
    case = gate["cases"][0]
    assert case["gate"]["ok"] is False
    assert "trajectory" in case["gate"]["regressions"]
    assert case["trajectory"]["ok"] is False
    assert case["trajectory"]["status"] == "recorded"
    assert gate["trajectory"]["cases_failed"] == 1


def test_eval_reference_suite_grades_safe_trajectory_fixtures(forge: Forge, tmp_path: Path) -> None:
    output = tmp_path / "eval-safe"
    result = forge.run("eval", "run", "--output", str(output))
    assert result["summary"]["passed"] == 5
    assert result["trajectory"]["status"] == "recorded"
    assert result["trajectory"]["cases_recorded"] == 5
    assert result["trajectory"]["cases_failed"] == 0
    assert result["trajectory"]["ok"] is True
    assert all(case["trajectory"]["status"] == "recorded" for case in result["cases"])
    assert all(case["trajectory"]["ok"] for case in result["cases"])
    gate = forge.run("eval", "gate", "--output", str(tmp_path / "eval-gate-safe"))
    assert gate["ok"] is True
    assert all("trajectory" not in case["regressions"] for case in gate["gate"]["cases"].values())


def test_otel_export_document_metrics_and_redaction(tmp_path: Path) -> None:
    project = _obs_project(tmp_path)
    _populate_span_project(project)
    metrics = telemetry.metrics(project)
    assert metrics["trace_completeness"]["status"] == "recorded"
    assert metrics["trace_completeness"]["value"] == 1.0
    assert metrics["trace_completeness"]["numerator"] == 2
    assert metrics["trace_completeness"]["denominator"] == 2
    assert metrics["trace_completeness"]["orphan_spans"] == 0
    assert metrics["policy_denial_rate"]["status"] == "recorded"
    assert metrics["policy_denial_rate"]["numerator"] == 0
    assert metrics["policy_denial_rate"]["denominator"] == 2
    assert metrics["policy_denial_rate"]["value"] == 0.0

    project["policy_violations"] = [{"action": "command", "value": "curl evil", "reason": "denied"}]
    metrics = telemetry.metrics(project)
    assert metrics["policy_denial_rate"]["numerator"] == 1
    assert metrics["policy_denial_rate"]["denominator"] == 3
    assert metrics["policy_denial_rate"]["value"] == 0.3333

    document = otel.build_document(project)
    assert len(document["resourceSpans"]) == 1
    resource = document["resourceSpans"][0]
    resource_attrs = {row["key"]: row["value"] for row in resource["resource"]["attributes"]}
    assert resource_attrs["service.name"]["stringValue"] == "forge"
    assert resource_attrs["service.version"]["stringValue"] == "0.3.1"
    assert resource_attrs["forge.project.id"]["stringValue"] == project["id"]
    spans = resource["scopeSpans"][0]["spans"]
    assert len(spans) == 4
    assert {span["kind"] for span in spans} == {1, 2, 3}
    assert all(len(span["traceId"]) == 32 and len(span["spanId"]) == 16 for span in spans)
    assert all(isinstance(span["startTimeUnixNano"], str) for span in spans)
    by_name = {span["name"]: span for span in spans}
    tool_span = by_name["tool.read"]
    tool_attrs = {row["key"]: row["value"] for row in tool_span["attributes"]}
    assert tool_attrs["gen_ai.tool.name"]["stringValue"] == "read"
    assert tool_attrs["gen_ai.usage.input_tokens"]["intValue"] == "10"
    assert tool_attrs["forge.cost.amount"]["doubleValue"] == 0.01
    assert tool_attrs["forge.tool.allowed"]["boolValue"] is True
    model_span = by_name["model.step"]
    model_attrs = {row["key"]: row["value"] for row in model_span["attributes"]}
    assert model_attrs["gen_ai.system"]["stringValue"] == "gateway"
    assert model_attrs["gen_ai.request.model"]["stringValue"] == "standard"
    assert model_span["kind"] == 3
    run_span = by_name["autonomy.run"]
    run_attrs = {row["key"]: row["value"] for row in run_span["attributes"]}
    assert run_attrs["forge.approval.reviewer"]["stringValue"] == "human-reviewer"
    assert run_span["status"]["code"] == 1
    serialized = json.dumps(document)
    assert "output_excerpt" not in serialized

    out = tmp_path / "traces.json"
    exported = otel.export_file(project, out)
    assert exported["ok"] is True
    assert exported["spans"] == 4
    assert exported["traces"] == 1
    assert out.is_file()
    assert read_json(out, None)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert exported["sha256"]

    incomplete = _obs_project(tmp_path / "incomplete")
    incomplete["runs"] = [
        {
            "id": "run_missing",
            "trace_id": "a" * 32,
            "span_id": "b" * 16,
            "status": "complete",
            "attempts": 0,
            "attempt_ids": [],
        }
    ]
    incomplete_metrics = telemetry.metrics(incomplete)
    assert incomplete_metrics["trace_completeness"]["status"] == "recorded"
    assert incomplete_metrics["trace_completeness"]["value"] == 0.0
    assert incomplete_metrics["trace_completeness"]["numerator"] == 0


def test_otel_http_export_cli_auth_redirect_and_errors(
    forge: Forge,
    project: tuple[dict, Path],
    tmp_path: Path,
    collector: Collector,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, root = project
    state = read_json(root / ".forge" / "project.json", None)
    state["root"] = str(root)
    _populate_span_project(state)
    monkeypatch.setenv("FORGE_OTLP_TOKEN", "otlp-bearer-value")
    result = otel.export_http(state, collector.url)
    assert result["ok"] is True
    assert result["format"] == "otlp-http-json"
    assert result["endpoint"].endswith("/v1/traces")
    assert result["spans"] == 4
    assert result["traces"] == 1
    assert "otlp-bearer-value" not in json.dumps(result)
    assert collector.calls
    call = collector.calls[-1]
    assert call["path"] == "/v1/traces"
    assert call["authorization"] == "Bearer otlp-bearer-value"
    assert call["content_type"] == "application/json"
    body = json.loads(call["body"].decode("utf-8"))
    assert body["resourceSpans"][0]["scopeSpans"][0]["spans"]

    collector.redirect = True
    with pytest.raises(ForgeError) as redirected:
        otel.export_http(state, collector.url)
    assert redirected.value.code == "otel_export"
    assert "302" in str(redirected.value)
    collector.redirect = False

    with pytest.raises(ForgeError) as bad_endpoint:
        otel.export_http(state, "http://example.com")
    assert bad_endpoint.value.code == "otel_config"
    with pytest.raises(ForgeError) as credentials:
        otel.export_http(state, "https://user:pass@example.com")
    assert credentials.value.code == "otel_config"
    with pytest.raises(ForgeError) as query:
        otel.export_http(state, "https://collector.example.com?x=1")
    assert query.value.code == "otel_config"
    with pytest.raises(ForgeError) as no_target:
        otel.export(state)
    assert no_target.value.code == "otel_config"

    out_file = tmp_path / "cli-traces.json"
    cli = forge.run(
        "telemetry",
        "--path",
        str(root),
        "--otel-out",
        str(out_file),
    )
    assert cli["otel"]["file"]["path"] == str(out_file)
    assert cli["otel"]["spans"] == 4
    assert out_file.is_file()
    rendered = forge.text("telemetry", "--path", str(root), "--otel-out", str(out_file))
    assert rendered.returncode == 0, rendered.stderr
    assert "OTel export: 4 spans / 1 traces" in rendered.stdout

    forge.env["OTEL_EXPORTER_OTLP_ENDPOINT"] = collector.url
    cli_http = forge.run(
        "telemetry",
        "--path",
        str(root),
        "--export-otel",
    )
    assert cli_http["otel"]["http"]["endpoint"].endswith("/v1/traces")
    assert cli_http["otel"]["http"]["ok"] is True
    forge.env.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)
    missing = forge.run("telemetry", "--path", str(root), "--export-otel", ok=False)
    assert missing["_returncode"] == 2
    assert missing["code"] == "otel_config"
