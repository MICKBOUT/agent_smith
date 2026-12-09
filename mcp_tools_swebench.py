from pathlib import Path
from fastmcp import FastMCP
from itertools import islice
from sandbox.docker_init import IMAGE_NAME as SANDBOX_IMAGE_NAME

import ast
import fnmatch
import re
import subprocess
import glob
import os
import shlex

mcp = FastMCP("SWE tools")

raw_workdir = os.environ.get("TESTBED_PATH") or os.getcwd()
WORKDIR = Path(raw_workdir).resolve()
if not WORKDIR.is_dir():
    raise NotADirectoryError(f"TESTBED_PATH is not a directory: {WORKDIR}")


def validate_mcp_paths(path_str: str, file: bool = True) -> Path:
    """
    This function validate a path.

    Args:
        path: The path to be validated.
        file: flag if the target path must be a file.

    Returns:
        Path: the absolute path.

    Raises:
        FileNotFoundError: If the file is not found.
        OSError: If the path can't be resolved.
        ValueError: If the path is not valid.
    """

    requested_path = Path(path_str)
    if ".." in requested_path.parts:
        raise ValueError("Parent-directory traversal is not allowed")
    if requested_path.is_absolute():
        try:
            requested_path = WORKDIR / requested_path.relative_to(Path("/testbed"))
        except ValueError:
            # Keep absolute host paths supported, then enforce the same
            # repository boundary below.
            pass

    path = (WORKDIR / requested_path).resolve()
    try:
        path.relative_to(WORKDIR)
    except ValueError as err:
        raise ValueError("Path must stay inside the SWE-bench repository") from err

    if not path.exists():
        raise FileNotFoundError(f"File {path_str} not found!")

    if file and not path.is_file():
        raise ValueError(f"Expected a file for {path_str}")
    elif not file and not path.is_dir():
        raise ValueError(f"Expected a directory. for {path_str}")

    return path


@mcp.tool
def read_file(filepath: str, start_line: int, end_line: int) -> str:
    """
    This function take a file path and return the lines between
    start_line and end_line included with index start a 1.
    The output uses the line-number format required by the evaluation tool.
    if end_line too big, max index is used.

    Args:
        filepath: the path of the file to be read.
        start_line: first line.
        end_line: end line.

    Returns:
        str: content of the file
        None: Error

    Raises:
        ValueError: start_line or end_line not valid
        OSError: For sys calls errors
    """
    if start_line <= 0 or end_line <= 0:
        raise ValueError("start_line and end_line must be non-nul positive integers.")

    if start_line > end_line:
        raise ValueError("end_line must be greater or equal to start_line!")

    file_path = validate_mcp_paths(filepath)

    try:
        with file_path.open("r", encoding="utf-8") as f:
            lines = list(islice(f, start_line-1, end_line))
            result = ""
            for i, line in enumerate(lines, start=start_line):
                result += f"{i}: {line}"

            return result
    except OSError:
        raise


@mcp.tool
def edit_file(filepath: str, old_str: str, new_str: str) -> str:
    """
    This function replace a string by another string in a file.

    Args:
        filepath: the path of the file to be edited.
        old_str: the target pattern to be replaced.
        new_str: the new string.

    Raises:
        ValueError: invalid pattern.
        OSError: sys calls errors
    """
    path_file = validate_mcp_paths(filepath)
    content = path_file.read_text(encoding="utf-8")

    count = content.count(old_str)

    if count == 0:
        raise ValueError(f"pattern not found in '{filepath}'.")
    if count > 1:
        raise ValueError(
            f"Ambiguous : '{old_str}' appear"
            f" {count} times. Please add more context."
        )

    new_content = content.replace(old_str, new_str, 1)
    path_file.write_text(new_content, encoding="utf-8")
    if path_file.suffix == ".py":
        try:
            ast.parse(new_content, filename=str(path_file))
        except SyntaxError as exc:
            return (
                f"Updated {filepath}, but the file has a Python syntax error at "
                f"line {exc.lineno}: {exc.msg}. Fix this before running tests."
            )
        return f"Updated {filepath}; Python syntax is valid."

    return f"Updated {filepath}."


@mcp.tool
def list_files(directory: str, pattern: str) -> str:
    """
    This functions take a target directory and return all the files in,
    according to the glob pattern.

    Args:
        directory: the path of the directory.
        pattern: glob pattern.

    Returns:
        str: all the files | Error message
    """
    try:
        directory_path = validate_mcp_paths(directory, file=False)
    except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
        return (
            f"Error: {exc} The requested directory must exist inside the "
            "SWE-bench repository. Inspect the repository root with "
            "list_files(directory='/testbed', pattern='*') and retry using "
            "an existing path."
        )

    files = glob.glob(pattern, root_dir=directory_path, recursive=True)
    resolved = [str((directory_path / file).resolve()) for file in files]

    if not resolved:
        return f"No files matched pattern {pattern!r} in {directory}."
    return "\n".join(resolved)


@mcp.tool
def search_code(pattern: str, file_pattern: str) -> str:
    """
    Perform a grep-like search in the codebase.

    Args:
        pattern: the pattern expression to find in.
        file_pattern: expected files.

    Returns:
        str: /absolute/path_to_file.py:<line_number> <line_content>
    """
    black_list = {".git", ".venv", "__pycache__", ".mypy_cache"}
    matches = ""
    for path in WORKDIR.rglob('*'):
        if any(part in black_list for part in path.parts):
            continue

        if path.is_file():
            relative_path = path.relative_to(WORKDIR).as_posix()
            if (
                fnmatch.fnmatch(relative_path, file_pattern)
                or fnmatch.fnmatch(path.name, file_pattern)
            ):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        lines = f.readlines()
                except UnicodeDecodeError:
                    # Repositories may contain binary or legacy-encoded files.
                    # They aren't searchable as UTF-8 source; skip only those
                    # files while allowing filesystem and regex errors through.
                    continue
                for i, line in enumerate(lines, start=1):
                    if re.search(pattern, line):
                        absolute = path.resolve()
                        matches += f"{absolute}:{i} {line}"
    return matches


@mcp.tool
def search_function_or_class_definition_in_code(name: str) -> str:
    """
    Find the definition of a function or a class.

    Args:
        name: the name of the class or function to search.

    Returns:
        str: the matches.
    """
    return search_code(f"class {name}", "*.py") + search_code(f"def {name}", "*.py")


@mcp.tool
def find_references(name: str, filepath: str, line: int) -> str:
    """
    Find all usages of a symbol (function or class).
    The output format must be similar to search_code format.
    """
    return search_code(f"{name}", "*.py")


@mcp.tool
def run_command(command: str, workdir: str) -> tuple[str, str, int]:
    """
    Execute a shell command in the specified working directory.
    Returns the command stdout, stderr, and exit code.

    Args:
        command: unix command.
        workdir: working directory.

    Returns:
        str: stdout + stderr + exit code.
    """
    working_directory = validate_mcp_paths(workdir, file=False)
    image = os.environ.get("SWEBENCH_IMAGE")
    container_id = os.environ.get("SWEBENCH_CONTAINER_ID")
    relative_workdir = working_directory.relative_to(WORKDIR)
    container_workdir = Path("/testbed") / relative_workdir
    if container_id:
        docker_command = [
            "docker", "exec",
            "--workdir", str(container_workdir),
            container_id,
            "bash", "-lc", command,
        ]
    elif image:
        docker_command = [
            "docker", "run", "--rm",
            "--volume", f"{WORKDIR}:/testbed",
            "--workdir", str(container_workdir),
            "--entrypoint", "bash", image, "-lc", command,
        ]
    else:
        docker_command = [
            "docker", "run", "--rm",
            "--network=none",
            "--memory=512m", "--memory-swap=512m",
            "--pids-limit", "64",
            "--volume", f"{WORKDIR}:/testbed",
            "--workdir", str(container_workdir),
            "--entrypoint", "sh", SANDBOX_IMAGE_NAME,
            "-c", command,
        ]

    result = subprocess.run(
        docker_command,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return (
        str(result.stdout) if result.stdout else "",
        str(result.stderr) if result.stderr else "",
        result.returncode
    )


@mcp.tool
def run_tests() -> tuple[str, str, int]:
    """Execute the evaluation script supplied for the current SWE-bench task."""
    eval_script = os.environ.get("SWEBENCH_EVAL_SCRIPT", "")
    if not eval_script.strip():
        raise RuntimeError(
            "SWEBENCH_EVAL_SCRIPT is not set; cannot run the task evaluation."
        )
    if not os.environ.get("SWEBENCH_CONTAINER_ID") and not os.environ.get(
        "SWEBENCH_IMAGE"
    ):
        raise RuntimeError(
            "A SWE-bench Docker container or image is required to run tests."
        )

    stdout, stderr, returncode = run_command(
        f"bash -lc {shlex.quote(eval_script)}",
        workdir=str(WORKDIR),
    )
    # SWE-bench scripts often don't use `set -e`: a failed test command can be
    # followed by a successful cleanup command, hiding the test failure status.
    test_output = stdout
    start_marker = ">>>>> Start Test Output"
    end_marker = ">>>>> End Test Output"
    if start_marker in test_output and end_marker in test_output:
        test_output = test_output.split(start_marker, 1)[1].split(end_marker, 1)[0]
    if re.search(
        r"(?im)^\s*(?:FAILED(?:\b|\s*\()|FAIL:|ERROR:)"
        r"|^\s*=+\s+.*\b\d+\s+failed\b",
        test_output + "\n" + stderr,
    ):
        returncode = returncode or 1

    def summarize(output: str, limit: int = 6000) -> str:
        if len(output) <= limit:
            return output
        omitted = len(output) - limit
        return (
            output[:limit // 2]
            + f"\n[... {omitted} characters omitted ...]\n"
            + output[-(limit // 2):]
        )

    status = "PASS" if returncode == 0 else "FAIL"
    stdout = (
        f"SWE-BENCH-TEST-STATUS: {status} (exit code {returncode})\n"
        + summarize(stdout)
    )
    return stdout, summarize(stderr, limit=2000), returncode


@mcp.tool
def get_patch() -> str:
    """
    Return the current git diff against HEAD.

    Returns:
        The complete diff, or a readable error if git diff failed.
    """
    stdout, stderr, returncode = run_command(
        "git add --intent-to-add -- . && "
        "git -c core.fileMode=false --no-pager diff HEAD --",
        str(WORKDIR),
    )
    if returncode:
        return f"git diff failed ({returncode}): {stderr}"
    return stdout


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
