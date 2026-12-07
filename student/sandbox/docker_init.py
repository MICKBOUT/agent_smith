import json
import socket
import subprocess
import tempfile
import sys

from pathlib import Path
from uuid import uuid4

from common.models import SandboxError

IMAGE_NAME = "agent-smith-sandbox"

CONTROL_DIRECTORY = "/run/sandbox-control"

CONTROL_SOCKET = f"{CONTROL_DIRECTORY}/sandbox.sock"
FINAL_ANSWER_SOCKET = f"{CONTROL_DIRECTORY}/final-answer.sock"
MCP_SOCKET = "/run/sandbox-control/mcp.sock"


class Container:
    """
    Class for executing python code in an isolated
    environnement with docker
    """

    MSG = "\033[34mBuilding sandbox image...\033[0m"

    def __init__(self, **kwargs) -> None:
        """First build of the container"""
        self.kwargs = kwargs
        build_dir = Path(__file__).resolve().parent / "build_context"

        if self.kwargs.get("quiet") is True:
            subprocess.run(
                ["docker", "build", "--quiet", "--tag", IMAGE_NAME, str(build_dir)],
                check=True,
                stdout=subprocess.DEVNULL
            )
        else:
            subprocess.run(
                ["docker", "build", "--quiet", "--tag", IMAGE_NAME, str(build_dir)],
                check=True
            )

    def run(self, args: list[str], timeout: int,
            max_memory: int, code: str,
            allowed_directories: list[str]) -> subprocess.CompletedProcess:
        """
        execute a single bloc of python code in an isolated
        environnment.

        Args:
            args: list of arguments for the child process.
            timeout: the timout limit for the process.
            max_memory: limit of memory which can be allocate.
            code: the code to be executed.
            allowed_directories: host directories to mount read-only.

        Returns:
            CompletedProcess: the result of the process.
        """

        # stdout is reserved for MCP JSON-RPC when called by the MCP server.
        if self.kwargs.get("quiet") is not True:
            print(self.MSG, file=sys.stderr)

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

        Raises
            ValueError: if the memory_mb value zero or negative.
            SandboxError: allowed directories errors.
        """

        if memory_mb <= 0:
            raise ValueError("max_memory_mb must be greater than zero")

        directory_mounts = self._allowed_directory_mounts(allowed_directories)

        container_name = f"agent-smith-repl-{uuid4().hex[:12]}"
        command = [
            "docker", "run",
            "--rm",  # delete instant the old container.
            "--name", container_name,
            "--memory", f"{memory_mb}m",
            "--memory-swap", f"{memory_mb}m",  # the limit of swap + memory !!!!
            "--network=none",
            "--pids-limit", "64",  # to avoid fork bomb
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
                str(memory_mb),
            ]
        )

        if self.kwargs.get("quiet") is not True:
            print(self.MSG, file=sys.stderr)

        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
        )
        return process, container_name

    @staticmethod
    def _allowed_directory_mounts(allowed_directories: list[str]) -> list[str]:
        """Build read-only Docker bind mounts for existing host directories."""
        mounts = []
        for directory in allowed_directories:
            if directory == "/testbed":
                continue
            configured_directory = Path(directory).expanduser()
            if not configured_directory.is_absolute():
                raise SandboxError(
                    f"Allowed directory must be absolute: {directory}"
                )

            host_directory = configured_directory.resolve()
            if not host_directory.is_dir():
                raise SandboxError(
                    f"Allowed directory does not exist: {directory}"
                )

            mounts.extend(
                [
                    "--mount",
                    (
                        "type=bind,"
                        f"source={host_directory},"
                        f"target={host_directory},readonly"
                    ),
                ]
            )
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
            container_name the name of the container to be stopped.
            force: force flag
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
