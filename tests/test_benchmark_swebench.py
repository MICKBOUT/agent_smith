import json
import sys
from types import SimpleNamespace

import benchmark_swebench
from benchmark_swebench import _read_validation_status, run


def test_run_streams_and_saves_output(tmp_path, capsys):
    log_file = tmp_path / "moulinette.log"

    exit_code = run(
        [sys.executable, "-c", "print('Correctness: FAILED')"],
        tmp_path,
        log_file=log_file,
    )

    assert exit_code == 0
    assert log_file.read_text(encoding="utf-8") == "Correctness: FAILED\n"
    assert "Correctness: FAILED" in capsys.readouterr().out


def test_read_validation_status_parses_ansi_and_missing_status():
    output = (
        "Correctness: \x1b[31mFAILED\x1b[0m\n"
        "Metrics: \x1b[32mVALID\x1b[0m\n"
        "Overall: \x1b[31mFAILED\x1b[0m\n"
    )

    assert _read_validation_status(output, "Correctness", "PASSED", "FAILED") is False
    assert _read_validation_status(output, "Metrics", "VALID", "INVALID") is True
    assert _read_validation_status(output, "Overall", "PASSED", "FAILED") is False
    assert _read_validation_status("", "Overall", "PASSED", "FAILED") is None


def test_select_new_task_ids_excludes_default_and_previous_tasks(tmp_path, monkeypatch):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    (task_dir / "used.json").write_text(
        json.dumps({"instance_id": "used__repo-1"}), encoding="utf-8"
    )
    previous_run = tmp_path / "runs" / "old-run"
    previous_run.mkdir(parents=True)
    (previous_run / "summary.json").write_text(
        json.dumps({"task_ids": ["used__repo-2"]}), encoding="utf-8"
    )

    candidates = [
        *benchmark_swebench.DEFAULT_TASK_IDS,
        "used__repo-1",
        "used__repo-2",
        "fresh__repo-1",
        "fresh__repo-2",
        "fresh__repo-3",
    ]
    monkeypatch.setattr(
        benchmark_swebench.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps(candidates), stderr=""
        ),
    )

    selected = benchmark_swebench.select_new_task_ids(tmp_path, 2, seed=42)

    assert selected == ["fresh__repo-1", "fresh__repo-2"]


def test_select_new_task_ids_fails_when_not_enough_fresh_tasks(tmp_path, monkeypatch):
    monkeypatch.setattr(
        benchmark_swebench.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps(["fresh__repo-1"]), stderr=""
        ),
    )

    try:
        benchmark_swebench.select_new_task_ids(tmp_path, 2)
    except RuntimeError as error:
        assert "Only 1 unused" in str(error)
    else:
        raise AssertionError("Expected insufficient fresh task selection to fail")


def test_provider_reliability_aggregates_real_run_metrics():
    metrics = benchmark_swebench.provider_reliability(
        [
            {
                "logged_request_count": 2,
                "average_logged_request_time_ms": 100,
                "logged_retries": 1,
                "agent_exit_code": 0,
                "solution_produced": True,
            },
            {
                "logged_request_count": 1,
                "average_logged_request_time_ms": 200,
                "logged_retries": 0,
                "agent_exit_code": 1,
                "solution_produced": False,
            },
        ]
    )

    assert metrics["average_response_time_ms"] == 400 / 3
    assert metrics["logged_retries"] == 1
    assert metrics["agent_runs_completed"] == 1
    assert metrics["agent_run_availability"] == 0.5


def test_main_uses_default_task_ids_directly(tmp_path, monkeypatch):
    args = SimpleNamespace(
        provider_url="https://example.invalid/v1/",
        model_name="test-model",
        task_ids=None,
        task_set=None,
        new_tasks=None,
        seed=42,
        results_dir=tmp_path,
        refresh_tasks=False,
    )
    monkeypatch.setattr(benchmark_swebench, "parse_args", lambda: args)
    monkeypatch.setattr(benchmark_swebench.shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setattr(benchmark_swebench, "configure_docker_host", lambda: None)
    monkeypatch.setattr(
        benchmark_swebench,
        "select_new_task_ids",
        lambda *args: (_ for _ in ()).throw(
            AssertionError("default task IDs should not trigger dynamic selection")
        ),
    )
    monkeypatch.setattr(benchmark_swebench, "dump_task", lambda *args: True)
    monkeypatch.setattr(
        benchmark_swebench,
        "run_task",
        lambda task_id, *args: {
            "task_id": task_id,
            "validation_passed": False,
            "agent_exit_code": 0,
            "solution_produced": True,
            "logged_request_count": 0,
            "logged_retries": 0,
        },
    )

    assert benchmark_swebench.main() == 0
    summaries = list((tmp_path / "runs").glob("*/summary.json"))
    assert len(summaries) == 1
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["task_ids"] == benchmark_swebench.DEFAULT_TASK_IDS
    assert len(summary["task_ids"]) == 7


def test_main_exits_successfully_when_a_solution_fails(tmp_path, monkeypatch):
    args = SimpleNamespace(
        provider_url="https://example.invalid/v1/",
        model_name="test-model",
        task_ids=["example__repo-1"],
        task_set=None,
        new_tasks=None,
        seed=None,
        results_dir=tmp_path,
        refresh_tasks=False,
    )
    monkeypatch.setattr(benchmark_swebench, "parse_args", lambda: args)
    monkeypatch.setattr(benchmark_swebench.shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setattr(benchmark_swebench, "configure_docker_host", lambda: None)
    monkeypatch.setattr(benchmark_swebench, "dump_task", lambda *args: True)
    monkeypatch.setattr(
        benchmark_swebench,
        "run_task",
        lambda *args: {"validation_passed": False},
    )

    assert benchmark_swebench.main() == 0


def test_main_fails_when_a_task_cannot_be_dumped(tmp_path, monkeypatch):
    args = SimpleNamespace(
        provider_url="https://example.invalid/v1/",
        model_name="test-model",
        task_ids=["example__repo-1"],
        task_set=None,
        new_tasks=None,
        seed=None,
        results_dir=tmp_path,
        refresh_tasks=False,
    )
    monkeypatch.setattr(benchmark_swebench, "parse_args", lambda: args)
    monkeypatch.setattr(benchmark_swebench.shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setattr(benchmark_swebench, "configure_docker_host", lambda: None)
    monkeypatch.setattr(benchmark_swebench, "dump_task", lambda *args: False)

    assert benchmark_swebench.main() == 1
