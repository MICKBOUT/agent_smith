import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from common.models import SandboxError

IMAGE_NAME = "agent-smith-sandbox"

CONTROL_DIRECTORY = "/run/sandbox-control"

CONTROL_SOCKET = f"{CONTROL_DIRECTORY}/sandbox.sock"
FINAL_ANSWER_SOCKET = f"{CONTROL_DIRECTORY}/final-answer.sock"
MCP_SOCKET = "/run/sandbox-control/mcp.sock"


class Container:
    """Build and manage the Docker container used to run sandbox code."""

    MSG = "\033[34mBuilding sandbox image...\033[0m"

    def __init__(self, quiet: bool = False) -> None:
        """Build the sandbox image once for this manager."""
        self.quiet = quiet
        build_dir = Path(__file__).resolve().parent / "build_context"

        if not self.quiet:
            print(self.MSG, file=sys.stderr)
        subprocess.run(
            ["docker", "build", "--quiet", "--tag", IMAGE_NAME, str(build_dir)],
            check=True,
            stdout=subprocess.DEVNULL if self.quiet else None,
        )

    def run(
        self,
        args: list[str],
        timeout: int,
        max_memory: int,
        code: str,
        allowed_directories: list[str],
    ) -> subprocess.CompletedProcess:
        """Run one code block in an isolated container.

        Args:
            args: list of arguments for the child process.
            timeout: Maximum run time in seconds.
            max_memory: Memory limit in megabytes.
            code: the code to be executed.
            allowed_directories: paths the sandbox may access. The task
                workspace is mounted read-write; other allowed paths use tmpfs.

        Returns:
            The subprocess result, including the captured final answer.
        """

        directory_mounts = self._allowed_directory_mounts(allowed_directories)

        with tempfile.TemporaryDirectory(prefix="sandbox-control-") as directory:
            socket_path = Path(directory) / "final-answer.sock"
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            listener.bind(str(socket_path))
            socket_path.chmod(0o666)
            listener.settimeout(0.1)

            container_name = f"agent-smith-exec-{uuid4().hex[:12]}"
            command = [
                "docker", "run",
                "--rm",
                "--name", container_name,
                "--interactive",
                "--read-only",
                "--env", "PYTHONDONTWRITEBYTECODE=1",
                f"--memory={max_memory}m", f"--memory-swap={max_memory}m",
                "--network=none",
                "--mount",
                f"type=bind,source={directory},target={CONTROL_DIRECTORY}",
            ]
            command.extend(directory_mounts)
            command.extend(
                [
                    IMAGE_NAME, "python", "worker.py", *args,
                    FINAL_ANSWER_SOCKET, str(max_memory),
                    json.dumps(allowed_directories),
                ]
            )
            try:
                result = subprocess.run(
                    command,
                    input=code,
                    text=True,
                    capture_output=True,
                    check=True,
                    timeout=timeout,
                )
                try:
                    result.final_answer = json.loads(listener.recv(200_000))
                except (socket.timeout, BlockingIOError):
                    result.final_answer = None
            finally:
                subprocess.run(
                    ["docker", "rm", "--force", container_name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                listener.close()

        return result

    def run_repl(
        self,
        args: list[str],
        control_directory: Path,
        memory_mb: int,
        allowed_directories: list[str],
    ) -> tuple[subprocess.Popen[bytes], str]:
        """
        Start one persistent container for an interactive REPL session.

        Args:
            args: arguments for the child process.
            control_directory: the unix socket location.
            memory_mb: the limit of memory it can be allocated.
            allowed_directories: list of allowed directories

        Returns:
            the process with the name of the container.

        Raises:
            ValueError: if the memory_mb value zero or negative.
            SandboxError: allowed directories errors.
        """

        if memory_mb <= 0:
            raise ValueError("max_memory_mb must be greater than zero")

        directory_mounts = self._allowed_directory_mounts(allowed_directories)

        container_name = f"agent-smith-repl-{uuid4().hex[:12]}"
        command = [
            "docker", "run",
            "--rm",  # Remove the container when it exits.
            "--name", container_name,
            "--read-only",
            "--memory", f"{memory_mb}m",
            "--memory-swap", f"{memory_mb}m",
            # Match the memory and swap limits to prevent extra swap use.
            "--network=none",
            "--pids-limit", "64",  # Limit the number of child processes.
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            "--mount",
            (
                "type=bind,"
                f"source={control_directory.resolve()},"
                f"target={CONTROL_DIRECTORY}"
            ),
        ]

        command.extend(directory_mounts)
        command.extend(
            [
                IMAGE_NAME, "python", "-B", "-u", "worker.py", *args,
                str(memory_mb), json.dumps(allowed_directories),
            ]
        )

        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
        )
        return process, container_name

    @staticmethod
    def _allowed_directory_mounts(allowed_directories: list[str]) -> list[str]:
        """Mount only configured paths, bridging /testbed to the task checkout."""
        mounts = []
        testbed_mounted = False
        for directory in allowed_directories:
            configured_directory = Path(directory)
            if (
                not configured_directory.is_absolute()
                or configured_directory == Path("/")
                or ".." in configured_directory.parts
            ):
                raise SandboxError(
                    f"Allowed directory must be an absolute non-root path: {directory}"
                )
            is_testbed_path = (
                configured_directory == Path("/testbed")
                or Path("/testbed") in configured_directory.parents
            )
            if is_testbed_path:
                if testbed_mounted:
                    continue
                host_directory = Path(
                    os.environ.get("TESTBED_PATH", os.getcwd())
                ).resolve()
                if not host_directory.is_dir():
                    raise SandboxError(
                        f"Task workspace does not exist: {host_directory}"
                    )
                mounts.extend([
                    "--mount",
                    f"type=bind,source={host_directory},target=/testbed",
                ])
                testbed_mounted = True
            else:
                mounts.extend([
                    "--tmpfs",
                    f"{configured_directory}:rw,nosuid,nodev,noexec,size=64m,mode=1777",
                ])
        return mounts

    @staticmethod
    def stop_interactive(
        process: subprocess.Popen[bytes],
        container_name: str,
        force: bool = False,
    ) -> None:
        """
        Stop the named container if its REPL session is still running.

        Args:
            process: the process to be stopped
            container_name: Name of the container to stop.
            force: Remove it without first waiting for normal exit.
        """
        if process.poll() is None and not force:
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass

        subprocess.run(
            ["docker", "rm", "--force", container_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
