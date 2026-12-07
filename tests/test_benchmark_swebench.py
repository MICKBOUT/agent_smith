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


def test_main_exits_successfully_when_a_solution_fails(tmp_path, monkeypatch):
    args = SimpleNamespace(
        provider_url="https://example.invalid/v1/",
        model_name="test-model",
        task_ids=["example__repo-1"],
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
        results_dir=tmp_path,
        refresh_tasks=False,
    )
    monkeypatch.setattr(benchmark_swebench, "parse_args", lambda: args)
    monkeypatch.setattr(benchmark_swebench.shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setattr(benchmark_swebench, "configure_docker_host", lambda: None)
    monkeypatch.setattr(benchmark_swebench, "dump_task", lambda *args: False)

    assert benchmark_swebench.main() == 1
