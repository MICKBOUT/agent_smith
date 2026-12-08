#!/usr/bin/env python3
"""Run SWE-bench tasks with one model/provider configuration and retain raw traces."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
MOULINETTE = ROOT / "moulinette"
STUDENT = ROOT / "student"
DEFAULT_TASK_IDS = [
    "django__django-14672",
    "sphinx-doc__sphinx-10449",
    "django__django-11299",
    "django__django-14493",
    "django__django-11551",
    "django__django-12143",
    "pydata__xarray-6938",
]
SWE_TIMEOUT_SECONDS = 900
ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def slug(value: str) -> str:
    """Return a filesystem-friendly identifier."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-") or "unnamed"


def run(command: list[str], cwd: Path, log_file: Path | None = None) -> int:
    """Stream command output to the terminal and optionally save it to a log."""
    print("\n$ " + shlex.join(command), flush=True)
    try:
        if log_file is None:
            return subprocess.run(command, cwd=cwd, check=False).returncode

        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            if process.stdout is None:
                raise RuntimeError("Failed to capture subprocess output")
            for line in process.stdout:
                print(line, end="", flush=True)
                log.write(line)
                log.flush()
            return process.wait()
    except FileNotFoundError as error:
        message = f"Command not found: {error.filename}"
        print(message, file=sys.stderr)
        if log_file is not None:
            with log_file.open("a", encoding="utf-8") as log:
                log.write(message + "\n")
        return 127


def _read_validation_status(
    output: str, label: str, passed_word: str, failed_word: str
) -> bool | None:
    output = ANSI_ESCAPE.sub("", output)
    statuses = re.findall(
        rf"^{re.escape(label)}:\s*({passed_word}|{failed_word})\s*$",
        output,
        flags=re.MULTILINE,
    )
    if not statuses:
        return None
    return statuses[-1] == passed_word


def load_json(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def configure_docker_host() -> None:
    """Expose the active Docker CLI context to SDK-based validation subprocesses."""
    if os.environ.get("DOCKER_HOST"):
        return

    try:
        result = subprocess.run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        print(f"Warning: could not inspect the Docker context: {error}", file=sys.stderr)
        return

    docker_host = result.stdout.strip()
    if result.returncode == 0 and docker_host:
        os.environ["DOCKER_HOST"] = docker_host
        print(f"Using Docker endpoint from active context: {docker_host}", flush=True)
    else:
        details = result.stderr.strip() or "no endpoint was returned"
        print(f"Warning: could not resolve active Docker context: {details}", file=sys.stderr)


def dump_task(task_id: str, task_file: Path, refresh: bool) -> bool:
    if task_file.exists() and not refresh:
        task = load_json(task_file)
        if task and task.get("instance_id") == task_id:
            print(f"Reusing task: {task_file}")
            return True
        print(f"Existing task file does not match {task_id}: {task_file}", file=sys.stderr)
        return False

    task_file.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "uv", "run", "--project", str(MOULINETTE), "moulinette_eval",
        "dump", "swebench", "--task-id", task_id, "--output", str(task_file),
    ]
    if run(command, ROOT) != 0:
        return False
    task = load_json(task_file)
    if not task or task.get("instance_id") != task_id:
        print(f"Task dump did not produce the expected task {task_id}", file=sys.stderr)
        return False
    return True


def select_new_task_ids(results_dir: Path, count: int, seed: int | None = None) -> list[str]:
    """Select random tasks outside the exam pool and all previously used tasks."""
    previously_used = set(DEFAULT_TASK_IDS)
    history_dirs = {results_dir.resolve(), (ROOT / "benchmark_results").resolve()}
    for history_dir in history_dirs:
        task_dir = history_dir / "tasks"
        if task_dir.is_dir():
            for task_file in task_dir.glob("*.json"):
                task = load_json(task_file)
                if task and isinstance(task.get("instance_id"), str):
                    previously_used.add(task["instance_id"])

        runs_dir = history_dir / "runs"
        if runs_dir.is_dir():
            for run_dir in runs_dir.iterdir():
                task_set = load_json(run_dir / "task_set.json")
                if task_set and isinstance(task_set.get("task_ids"), list):
                    previously_used.update(
                        task_id for task_id in task_set["task_ids"]
                        if isinstance(task_id, str)
                    )
                summary = load_json(run_dir / "summary.json")
                if not summary:
                    continue
                if isinstance(summary.get("task_ids"), list):
                    previously_used.update(
                        task_id for task_id in summary["task_ids"]
                        if isinstance(task_id, str)
                    )
                previously_used.update(
                    result["task_id"]
                    for result in summary.get("results", [])
                    if isinstance(result, dict) and isinstance(result.get("task_id"), str)
                )

    selector_code = f'''\
import io, json, random
from contextlib import redirect_stdout
with redirect_stdout(io.StringIO()):
    from moulinette.swebench.interact import Difficulty, InteractSweBench
    if {seed!r} is not None:
        random.seed({seed!r})
    candidates = InteractSweBench().list_instances(
        repo_pattern=".*",
        difficulty=[difficulty.value for difficulty in Difficulty],
        exclude_exam_pool=True,
        limit=None,
    )
print(json.dumps(candidates))
'''
    command = [
        "uv", "run", "--project", str(MOULINETTE), "python", "-c", selector_code,
    ]
    environment = os.environ.copy()
    environment.pop("VIRTUAL_ENV", None)
    try:
        selection = subprocess.run(
            command,
            cwd=MOULINETTE,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as error:
        raise RuntimeError(f"Could not discover SWE-bench tasks: {error}") from error
    if selection.returncode != 0:
        details = selection.stderr.strip() or selection.stdout.strip()
        raise RuntimeError(f"SWE-bench task discovery failed: {details}")
    try:
        candidates = json.loads(selection.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("Task discovery returned invalid JSON") from error

    fresh_candidates = [
        task_id for task_id in candidates
        if isinstance(task_id, str) and task_id not in previously_used
    ]
    if len(fresh_candidates) < count:
        raise RuntimeError(
            f"Only {len(fresh_candidates)} unused SWE-bench tasks are available; "
            f"{count} requested."
        )
    return fresh_candidates[:count]


def solution_metrics(solution_file: Path) -> dict[str, Any]:
    solution = load_json(solution_file)
    if solution is None:
        return {}

    steps = solution.get("steps") or []
    request_times = [
        float(step["request_time_ms"])
        for step in steps
        if isinstance(step, dict) and step.get("request_time_ms") is not None
    ]
    retry_counts = [
        int(step.get("retries", 0))
        for step in steps
        if isinstance(step, dict)
    ]
    return {
        "agent_claimed_success": solution.get("success"),
        "iterations": solution.get("iterations"),
        "logged_step_count": len(steps),
        "logged_request_count": len(request_times),
        "total_requests": solution.get("total_requests"),
        "total_input_tokens": solution.get("total_input_tokens"),
        "total_output_tokens": solution.get("total_output_tokens"),
        "agent_reported_time_seconds": solution.get("total_time_seconds"),
        "average_logged_request_time_ms": mean(request_times) if request_times else None,
        "logged_retries": sum(retry_counts),
    }


def provider_reliability(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize provider-facing metrics available from real run traces."""
    request_count = sum(
        int(record.get("logged_request_count", 0))
        for record in records
        if isinstance(record.get("logged_request_count"), (int, float))
    )
    total_request_time = sum(
        float(record.get("average_logged_request_time_ms", 0))
        * int(record.get("logged_request_count", 0))
        for record in records
        if record.get("average_logged_request_time_ms") is not None
    )
    attempted_runs = len(records)
    completed_runs = sum(
        record.get("agent_exit_code") == 0 and record.get("solution_produced") is True
        for record in records
    )
    return {
        "average_response_time_ms": (
            total_request_time / request_count if request_count else None
        ),
        "logged_retries": sum(int(record.get("logged_retries", 0)) for record in records),
        "agent_runs_completed": completed_runs,
        "agent_run_availability": (
            completed_runs / attempted_runs if attempted_runs else None
        ),
        "availability_note": (
            "Agent-run completion is a proxy, not a direct provider uptime measurement; "
            "the agent output schema does not expose every failed API attempt."
        ),
    }


def run_task(
    task_id: str,
    task_file: Path,
    solution_file: Path,
    model_name: str,
    provider_url: str,
) -> dict[str, Any]:
    solution_file.parent.mkdir(parents=True, exist_ok=True)
    solution_file.unlink(missing_ok=True)

    agent_command = [
        "uv", "run", "--project", str(STUDENT), "python", "-m", "agent_swebench",
        "--task-file", str(task_file),
        "--output", str(solution_file),
        "--model-name", model_name,
        "--provider-url", provider_url,
    ]
    command = [
        "uv", "run", "--project", str(MOULINETTE), "moulinette_eval",
        "run-agent", str(SWE_TIMEOUT_SECONDS), shlex.join(agent_command),
    ]

    print(f"\n===== Agent run: {task_id} =====", flush=True)
    started = time.monotonic()
    agent_log_file = solution_file.with_name(f"{solution_file.stem}_agent.log")
    agent_exit_code = run(command, STUDENT, log_file=agent_log_file)
    agent_elapsed = time.monotonic() - started

    validation_exit_code: int | None = None
    validation_log_file: Path | None = None
    correctness_passed: bool | None = None
    metrics_passed: bool | None = None
    overall_passed: bool | None = None
    if solution_file.exists():
        print(f"\n===== Validation: {task_id} =====", flush=True)
        # Match moulinette-swe: run validation in a user namespace so file
        # ownership in Docker upload archives is mapped to container root.
        validation_command = [
            "env", "-u", "VIRTUAL_ENV",
            "unshare", "--user", "--map-root-user",
            "uv", "run", "--project", str(MOULINETTE), "moulinette_eval",
            "validate", "swebench", str(task_file), str(solution_file),
        ]
        validation_log_file = solution_file.with_name(
            f"{solution_file.stem}_moulinette.log"
        )
        validation_exit_code = run(
            validation_command, MOULINETTE, log_file=validation_log_file
        )
        validation_output = validation_log_file.read_text(encoding="utf-8")
        correctness_passed = _read_validation_status(
            validation_output, "Correctness", "PASSED", "FAILED"
        )
        metrics_passed = _read_validation_status(
            validation_output, "Metrics", "VALID", "INVALID"
        )
        overall_passed = _read_validation_status(
            validation_output, "Overall", "PASSED", "FAILED"
        )
    else:
        print(f"No solution file was produced for {task_id}.", file=sys.stderr)

    record: dict[str, Any] = {
        "task_id": task_id,
        "model_name": model_name,
        "provider_url": provider_url,
        "agent_exit_code": agent_exit_code,
        "agent_elapsed_seconds": round(agent_elapsed, 3),
        "validation_exit_code": validation_exit_code,
        "validation_passed": validation_exit_code == 0 and overall_passed is True,
        "moulinette_correctness_passed": correctness_passed,
        "moulinette_metrics_passed": metrics_passed,
        "moulinette_overall_passed": overall_passed,
        "solution_produced": solution_file.exists(),
        "task_file": display_path(task_file),
        "solution_file": display_path(solution_file),
        "agent_output_file": display_path(agent_log_file),
        "moulinette_output_file": (
            display_path(validation_log_file) if validation_log_file else None
        ),
    }
    record.update(solution_metrics(solution_file))
    return record


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Test one model/provider on SWE-bench tasks and save solutions, raw logs, "
            "and metrics for later analysis."
        )
    )
    parser.add_argument("--provider-url", required=True, help="OpenAI-compatible provider base URL")
    parser.add_argument("--model-name", required=True, help="Provider's model identifier")
    task_selection = parser.add_mutually_exclusive_group()
    task_selection.add_argument(
        "--task-ids", nargs="+",
        help="Explicit SWE-bench instance IDs (default: DEFAULT_TASK_IDS)",
    )
    task_selection.add_argument(
        "--task-set", type=Path,
        help="task_set.json from a previous run, to test another model on the same tasks",
    )
    task_selection.add_argument(
        "--new-tasks", type=int, metavar="COUNT",
        help="Randomly select this many unused tasks, excluding the exam pool and prior runs",
    )
    parser.add_argument(
        "--seed", type=int,
        help="Optional random seed for reproducible --new-tasks selection",
    )
    parser.add_argument(
        "--results-dir", type=Path, default=ROOT / "benchmark_results",
        help="Directory for shared task files, per-run solutions, and summary JSON",
    )
    parser.add_argument(
        "--refresh-tasks", action="store_true",
        help="Redump task files instead of reusing existing files",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if shutil.which("uv") is None:
        print("uv was not found on PATH.", file=sys.stderr)
        return 2
    if not MOULINETTE.is_dir() or not STUDENT.is_dir():
        print("Run this script from the Agent Smith repository.", file=sys.stderr)
        return 2

    configure_docker_host()

    results_dir = args.results_dir
    if not results_dir.is_absolute():
        results_dir = (ROOT / results_dir).resolve()

    fresh_selection = args.new_tasks is not None
    if args.new_tasks is not None:
        new_task_count = args.new_tasks
        if new_task_count < 1:
            print("--new-tasks must be at least 1.", file=sys.stderr)
            return 2
        try:
            task_ids = select_new_task_ids(results_dir, new_task_count, args.seed)
        except RuntimeError as error:
            print(str(error), file=sys.stderr)
            return 2
        print("Selected unused SWE-bench tasks:")
        for task_id in task_ids:
            print(f"  - {task_id}")
    elif args.task_set is not None:
        task_set_path = args.task_set
        if not task_set_path.is_absolute():
            task_set_path = (ROOT / task_set_path).resolve()
        task_set = load_json(task_set_path)
        task_ids = task_set.get("task_ids") if task_set else None
        if not isinstance(task_ids, list) or not task_ids or not all(
            isinstance(task_id, str) for task_id in task_ids
        ):
            print(f"Invalid task set file: {display_path(task_set_path)}", file=sys.stderr)
            return 2
    else:
        task_ids = args.task_ids or DEFAULT_TASK_IDS

    provider_host = urlparse(args.provider_url).netloc or args.provider_url
    started_at = datetime.now().astimezone().isoformat()
    run_name = (
        f"{slug(provider_host)}__{slug(args.model_name)}__"
        f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    )
    run_dir = results_dir / "runs" / run_name
    task_dir = results_dir / "tasks"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "task_set.json").write_text(
        json.dumps(
            {
                "task_ids": task_ids,
                "selection_seed": args.seed if fresh_selection else None,
                "source_task_set": (
                    display_path(args.task_set) if args.task_set is not None else None
                ),
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    summary_file = run_dir / "summary.json"
    summary: dict[str, Any] = {
        "run_name": run_name,
        "started_at": started_at,
        "status": "running",
        "model_name": args.model_name,
        "provider_url": args.provider_url,
        "task_ids": task_ids,
        "results": [],
        "passed": 0,
        "total": len(task_ids),
        "provider_reliability": provider_reliability([]),
        "selection_seed": args.seed if fresh_selection else None,
        "note": (
            "Pass/fail is based on Moulinette validation, not the agent's success claim. "
            "Per-task solution JSON and agent/Moulinette logs are saved in this run directory. "
            "Request-time and retry figures reflect the agent's solution-step logs; "
            "verify retry logging completeness before using them as provider reliability data."
        ),
    }
    summary_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    records: list[dict[str, Any]] = []
    task_dump_failed = False
    for task_id in task_ids:
        task_file = task_dir / f"{slug(task_id)}.json"
        if not dump_task(task_id, task_file, args.refresh_tasks):
            task_dump_failed = True
            records.append({
                "task_id": task_id,
                "model_name": args.model_name,
                "provider_url": args.provider_url,
                "validation_passed": False,
                "error": "Task dump failed or task file did not match requested ID",
                "task_file": display_path(task_file),
            })
            continue

        solution_file = run_dir / f"{slug(task_id)}_solution.json"
        records.append(
            run_task(
                task_id,
                task_file,
                solution_file,
                args.model_name,
                args.provider_url,
            )
        )
        summary["results"] = records
        summary["passed"] = sum(
            record.get("validation_passed", False) is True for record in records
        )
        summary["provider_reliability"] = provider_reliability(records)
        summary_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    summary["status"] = "completed_with_task_dump_errors" if task_dump_failed else "completed"
    summary["results"] = records
    summary["passed"] = sum(
        record.get("validation_passed", False) is True for record in records
    )
    summary["provider_reliability"] = provider_reliability(records)
    summary["total"] = len(records)
    summary_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"\nRun summary: {display_path(summary_file)}")
    print(f"Validated pass rate: {summary['passed']}/{summary['total']}")
    return 1 if task_dump_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
