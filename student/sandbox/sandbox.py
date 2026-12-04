"""
#  todo man exposed in the sandbox.
"""

import sys
import json
import subprocess
import codeop
import readline  # noqa, for better input, do not delete
import socket
import select
import time
import argparse
import tempfile
import uuid
import signal
import asyncio
import os

import shlex
from pathlib import Path
from urllib.parse import urlparse

from common.models import SandboxError, SandboxConfig

from .docker_init import Container, CONTROL_SOCKET, FINAL_ANSWER_SOCKET, MCP_SOCKET
from .sandbox_loader import load_python_file, load_json_template

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


class Mode:
    def __init__(self, mode: str, value: str):
        self.mode: str = mode.upper()
        if self.mode == "STDIO":
            self.value = shlex.split(value)
            if self.value[0] not in ["python", "python3"]:
                raise ValueError(
                    "command must use a valid python interpreter."
                )

            self.transport = StdioTransport(
                command=sys.executable, args=self.value[1:],
                env={"TESTBED_PATH": os.environ.get("TESTBED_PATH")}
            )
        else:
            self.value: list[str] = [value]
            self.transport = value


class Sandbox:
    """Basic class for sandboxing and executing python code."""

    RESET = "\001\033[0m\002"
    SAND = "\001\033[1;38;2;194;178;128m\002"
    BOX = "\001\033[1;38;2;80;150;255m\002"
    NAME = f"{SAND}sand{BOX}box{RESET}> "

    LOGO = "logo"  # todo: choose an ascii logo.

    LOGO = "\n".join(LOGO)

    def __init__(self, config: SandboxConfig, mode: Mode | None = None, **kwargs) -> None:
        """
        init the config and init the container.

        Args:
            config: The sandbox config.
        """
        self.quiet = kwargs.get("quiet", False)
        if self.quiet not in [True, False]:
            self.quiet = False

        self.mode = mode
        self.tools = []

        if not self.quiet:
            print(self.LOGO, file=sys.stderr)
            if self.mode is not None:
                print(f"Running sandbox with {mode.mode} mode.")
            else:
                print("Running native sandbox mode.")

        self.config = config
        self.timeout = config.max_execution_time_seconds
        self.authorized_imports = config.authorized_imports
        self.max_memory = config.max_memory_mb
        self.allowed_directories = config.allowed_directories

        self.container = Container(quiet=self.quiet)

    async def setup_tools(self, mode: Mode | None):  # todo test with http server
        if mode is None:
            return None

        else:
            async with Client(mode.transport) as client:
                self.tools = await client.list_tools()

    def print_tools(self):
        if self.tools is None:
            print("None")
            return None
        for tool in self.tools:
            print(tool.name)

    def repl(self) -> None:
        """
        launch an interactive sandboxed REPL.
        """
        temporary_directory = tempfile.TemporaryDirectory(
            prefix="sandbox-control-"
        )
        control_directory = Path(temporary_directory.name)
        control_directory.chmod(0o711)

        mcp_socket_path = control_directory / Path(MCP_SOCKET).name
        mcp_listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        mcp_listener.bind(str(mcp_socket_path))
        mcp_socket_path.chmod(0o666)
        mcp_listener.listen(1)
        mcp_listener.settimeout(0.2)

        control_socket_path = control_directory / Path(CONTROL_SOCKET).name
        control_listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        control_listener.bind(str(control_socket_path))
        control_socket_path.chmod(0o666)
        control_listener.listen(1)
        control_listener.settimeout(0.2)  # its for recv and accept ops

        final_answer_path = control_directory / Path(FINAL_ANSWER_SOCKET).name
        final_answer_listener = None

        worker = None
        control = None
        mcp_conn = None

        container_name = f"agent-smith-repl-{uuid.uuid4().hex[:12]}"
        handled_signals = (signal.SIGHUP, signal.SIGTERM)
        previous_handlers = {
            signum: signal.getsignal(signum) for signum in handled_signals
        }

        def stop_on_parent_exit(signum, frame) -> None:
            del signum, frame
            raise KeyboardInterrupt

        for signum in handled_signals:
            signal.signal(signum, stop_on_parent_exit)

        try:
            final_answer_listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            final_answer_listener.bind(str(final_answer_path))
            final_answer_path.chmod(0o666)
            final_answer_listener.setblocking(False)

            worker, container_name = self.container.run_repl(
                [" ".join(self.authorized_imports), FINAL_ANSWER_SOCKET],
                control_directory,
                self.config.max_memory_mb,
                self.config.allowed_directories,
            )

            startup_deadline = time.monotonic() + 10
            while control is None:
                try:
                    control, _ = control_listener.accept()
                except socket.timeout:
                    if worker.poll() is not None:
                        raise RuntimeError(
                            "The Docker worker stopped before connecting with"
                            f"exit code {worker.returncode}."
                        )
                    if time.monotonic() >= startup_deadline:
                        raise TimeoutError(
                            "The Docker worker did not connect to its "
                            "Unix control socket."
                        )

            while mcp_conn is None:
                try:
                    mcp_conn, _ = mcp_listener.accept()
                except socket.timeout:
                    if worker.poll() is not None:
                        raise RuntimeError(
                            "The Docker worker stopped before connecting to MCP socket."
                        )
                    if time.monotonic() >= startup_deadline:
                        raise TimeoutError(
                            "The Docker worker did not connect to its MCP socket."
                        )

            tools_payload = {
                "tools": [
                    {"name": tool.name, "description": tool.description or ""}
                    for tool in self.tools
                ]
            }
            mcp_conn.sendall((json.dumps(tools_payload) + "\n").encode("utf-8"))

            while True:
                if worker.poll() is not None:
                    print("Sandbox worker stopped.", file=sys.stderr)
                    break

                line = input(Sandbox.NAME)

                if line.strip() == "exit":
                    break
                if not line.strip():
                    continue

                lines = [line]
                while True:
                    source = "\n".join(lines)
                    try:
                        finished = codeop.compile_command(source)
                    except IndentationError as error:
                        # A blank line after a compound header (for example
                        # ``def b():``) does not finish the block: its body is
                        # still required.
                        finished = None if "expected an indented block" in str(error) else False
                    except SyntaxError:
                        finished = False

                    if finished is not None:
                        break
                    lines.append(input("........."))

                code = "\n".join(lines) + "\n"
                # JSON framing keeps blank lines inside the source from being
                # mistaken for the end of a message by the worker.
                control.sendall((json.dumps(code) + "\n").encode("utf-8"))
                self._wait_return_code(control, worker, container_name)
                try:
                    answer = final_answer_listener.recv(200_000).decode("utf-8")
                except (BlockingIOError, UnicodeDecodeError):
                    answer = None
                if answer is not None:
                    print(f"final_answer: {answer}")
                time.sleep(0.001)

        except EOFError:
            pass
        except KeyboardInterrupt:
            print("\nBye!")
        finally:
            if control is not None:
                control.close()
            if final_answer_listener is not None:
                final_answer_listener.close()
            control_listener.close()
            if worker is not None:
                self.container.stop_interactive(worker, container_name)
            temporary_directory.cleanup()
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)

    def _wait_return_code(
        self,
        control: socket.socket,
        worker: subprocess.Popen[bytes],
        container_name: str,
    ) -> int:
        """
        Wait for the worker's one-byte status for the submitted code block.

        Args:
            control: the AF socket.
            worker: child process.
            container_name: container name.

        Returns:
            0: code executed without an exception
            1: code raised an exception

        Raises:
            SandboxError: if a timeout occurs
            RuntimeError: if the socket is closed.
        """
        runtime = time.monotonic()
        while True:
            readable, _, _ = select.select(
                [control], [], [], 0.1)

            if not readable:
                if time.monotonic() - runtime > self.timeout:
                    self.container.stop_interactive(
                        worker,
                        container_name,
                        force=True,
                    )
                    raise SandboxError("TimeoutExpired!")
                if worker.poll() is not None:
                    print("Worker stopped.", file=sys.stderr)
                    raise RuntimeError("Sandbox worker stopped.")
                continue

            status = control.recv(1)

            if status == b"\x00":
                return 0
            elif status == b"\x01":
                return 1
            elif status == b"":
                raise RuntimeError("Sandbox worker closed the control socket.")
            raise RuntimeError(f"Unknown worker status: {status!r}")

    def execute(self, code: str) -> subprocess.CalledProcessError | subprocess.CompletedProcess:
        """
        Execute code in a sandboxed python environnement.

        Args:
            code: The python code to be executed.

        Returns:
            CalledProcessError: result of an error raised during execution
            CompletedProcess: result of a successful execution.

        Raises:
            SandboxError: when the code timeout.
        """
        try:
            result = self.container.run(
                [" ".join(self.authorized_imports), "--single"],
                self.timeout,
                self.max_memory,
                code,
                self.allowed_directories,
            )

        except subprocess.TimeoutExpired:
            raise SandboxError("TimeoutExpired!")
        except subprocess.CalledProcessError as err:
            return err

        return result

#  todo change docs and type hints
def parse_args() -> tuple[SandboxConfig, str | None] | None:
    """
    parser with argparse to load a config template file.

    Returns:
        tuple[SandboxConfig, str]: The loaded model or default model
        with the python code to be executed.
        None: if any error has occured.
    """
    mode = None
    parser = argparse.ArgumentParser(
        description="CLI tool for sandbox"
    )

    parser.add_argument(
        "template",
        nargs="?",
        type=Path,
        default=None,
        help="path of the sandbox config tempate (json file)"
    )

    parser.add_argument(
        "-e", "--execute",
        type=Path,
        default=None,
        help="Execute a single python file."
    )

    parser.add_argument(
        "--mcp-stdio",
        type=str,
        default=None,
        help="Allow to run sandbox with MBPP tools. (stdio)"
    )

    parser.add_argument(
        "--mcp-server",
        default=None,
        help="Allow to run sandbox with MBPP tools. (http)"
    )

    model = None
    code = None
    args = parser.parse_args()

    if args.mcp_server is not None and args.mcp_stdio is not None:
        raise SandboxError("You can't use stdio + http mode for MCP!")

    if args.mcp_server is not None:
        if not bool(urlparse(args.mcp_server).netloc):
            raise ValueError(f"{args.mcp_server} is not valid for mcp server!")
        else:
            mode = Mode("SERVER", args.mcp_server)

    if args.mcp_stdio is not None:
        try:
            filename = Path(args.mcp_stdio.split(" ")[-1])
        except Exception:
            raise ValueError(f"{filename} is not a valid file!")
        else:
            mode = Mode("STDIO", args.mcp_stdio)

    if args.execute is not None:
        code = load_python_file(args.execute)
        if code is None:
            return None
        print(f"Running {args.execute} with sandbox...")

    if args.template:
        print(f"Loading {args.template}...")
        model = load_json_template(args.template)
    else:
        if code is None:
            print("Running sandbox's REPL with default config.")

    if model is not None:
        return model, code, mode

    if args.template:
        print("Fallback with default config")

    return SandboxConfig(), code, mode


async def async_main() -> None:
    """Main function for uv run sandbox command."""
    try:
        args = parse_args()
    except (ValueError, SandboxError) as err:
        print(err)
        return

    if args is None:
        return

    config, code, mode = args
    sandbox = Sandbox(config, mode)
    await sandbox.setup_tools(mode)
    sandbox.print_tools()

    if code is None:
        try:
            sandbox.repl()
        except Exception as e:
            print(e)
    else:
        try:
            result = sandbox.execute(code)
        except SandboxError as e:
            print(e)
        else:
            if result.stdout:
                print(result.stdout)
            if result.stderr:
                print(result.stderr)

            print(f"Code executed with exit code {result.returncode}.")


def main():
    try:
        asyncio.run(async_main())
    except OSError as err:
        print(err)
