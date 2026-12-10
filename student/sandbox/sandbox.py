"""Interactive Docker sandbox with optional MCP connections."""

import argparse
import asyncio
import codeop
import json
import os
import readline  # noqa: needed for interactive input history
import select
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse


from common.models import SandboxError, SandboxConfig

from .docker_init import Container, CONTROL_SOCKET, FINAL_ANSWER_SOCKET, MCP_SOCKET
from .sandbox_loader import load_json_template

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MCP_OUTPUT_LIMIT = 20_000


def _jsonable(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value


def _limit_mcp_output(value):
    serialized = json.dumps(_jsonable(value), ensure_ascii=False, default=str)
    if len(serialized) <= MCP_OUTPUT_LIMIT:
        return _jsonable(value)
    omitted = len(serialized) - MCP_OUTPUT_LIMIT
    return (
        serialized[:MCP_OUTPUT_LIMIT]
        + f"\n[TRUNCATED: MCP output exceeded {MCP_OUTPUT_LIMIT} characters; "
        f"{omitted} characters omitted.]"
    )


def _build_sandbox_manual(tools, resources, resource_templates, prompts) -> str:
    lines = ["Connected MCP server manual:", "Tools:"]
    for tool in tools:
        lines.append(
            f"- {tool.name}: {tool.description or ''}; parameters: "
            f"{json.dumps(_jsonable(tool.input_schema), ensure_ascii=False)}"
        )
    lines.append("Resources (read with read_mcp_resource(uri)):")
    for resource in resources:
        info = _jsonable(resource)
        lines.append(
            f"- {info.get('name', '')} ({info.get('uri', '')}): "
            f"{info.get('description', '')}"
        )
    lines.append("Resource templates (read a concrete URI with read_mcp_resource(uri)):")
    for template in resource_templates:
        info = _jsonable(template)
        lines.append(
            f"- {info.get('name', '')} ({info.get('uriTemplate', '')}): "
            f"{info.get('description', '')}"
        )
    lines.append("Prompts (retrieve with get_mcp_prompt(name, arguments={...})):")
    for prompt in prompts:
        info = _jsonable(prompt)
        lines.append(
            f"- {info.get('name', '')}: {info.get('description', '')}; "
            f"arguments: {json.dumps(info.get('arguments', []), ensure_ascii=False)}"
        )
    return "\n".join(lines)


class Mode:
    def __init__(self, mode: str, value: str):
        self.mode: str = mode.upper()
        if self.mode == "STDIO":
            command = shlex.split(value)
            if not command or command[0] not in {"python", "python3"}:
                raise ValueError(
                    "command must use a valid python interpreter."
                )

            server_args = command[1:]
            if server_args:
                server_script = Path(server_args[0])
                root_script = PROJECT_ROOT / server_script
                if (
                    not server_script.is_absolute()
                    and not server_script.exists()
                    and root_script.is_file()
                ):
                    server_args[0] = str(root_script)
            transport_args = {"command": sys.executable, "args": server_args}
            testbed_path = os.environ.get("TESTBED_PATH")
            if testbed_path:
                transport_args["env"] = os.environ.copy()
            self.transport = StdioTransport(**transport_args)
        else:
            self.transport = value


class Sandbox:
    """Basic class for sandboxing and executing python code."""

    RESET = "\001\033[0m\002"
    SAND = "\001\033[1;38;2;194;178;128m\002"
    BOX = "\001\033[1;38;2;80;150;255m\002"
    NAME = f"{SAND}sand{BOX}box{RESET}> "

    LOGO = (
        "                         ____              ",
        "   _________ _____  ____/ / /_  ____  _  __",
        "  / ___/ __ `/ __ \/ __  / __ \/ __ \| |/_/",  # noqa
        " (__  ) /_/ / / / / /_/ / /_/ / /_/ />  <  ",  # noqa
        "/____/\__,_/_/ /_/\__,_/_.___/\____/_/|_|  ",  # noqa
        "                                           "
    )

    LOGO = "\n".join(LOGO)

    def __init__(
        self,
        config: SandboxConfig,
        mode: Mode | None = None,
        quiet: bool = False,
    ) -> None:
        """
        init the config and init the container.

        Args:
            config: The sandbox config.
        """
        self.quiet = quiet

        self.mode = mode
        self.tools = []
        self.resources = []
        self.resource_templates = []
        self.prompts = []
        self.sandbox_manual = _build_sandbox_manual([], [], [], [])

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

    async def setup_tools(self, client: Client | None) -> None:
        """Discover the connected server's tools, resources, and prompts."""
        if client is None:
            self.tools = []
            self.resources = []
            self.resource_templates = []
            self.prompts = []
            self.sandbox_manual = _build_sandbox_manual([], [], [], [])
            return

        self.tools = await client.list_tools()
        for attribute, method_name in (
            ("resources", "list_resources"),
            ("resource_templates", "list_resource_templates"),
            ("prompts", "list_prompts"),
        ):
            try:
                setattr(self, attribute, await getattr(client, method_name)())
            except Exception:
                # MCP servers may implement tools without resources or prompts.
                setattr(self, attribute, [])
        self.sandbox_manual = _build_sandbox_manual(
            self.tools, self.resources, self.resource_templates, self.prompts
        )

    def print_tools(self) -> None:
        for tool in self.tools:
            print(tool.name)

    async def repl(self, mcp_client: Client | None = None) -> None:
        """Launch an interactive sandboxed REPL."""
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
        mcp_reader = None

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

            startup_deadline = time.monotonic() + 30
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

            mcp_reader = mcp_conn.makefile("r", encoding="utf-8")
            tools_payload = {
                "tools": [
                    {
                        "name": tool.name,
                        "description": tool.description or "",
                        "inputSchema": tool.input_schema,
                    }
                    for tool in self.tools
                ],
                "resources": [_jsonable(item) for item in self.resources],
                "resource_templates": [
                    _jsonable(item) for item in self.resource_templates
                ],
                "prompts": [_jsonable(item) for item in self.prompts],
                "manual": self.sandbox_manual,
            }
            mcp_conn.sendall((json.dumps(tools_payload) + "\n").encode("utf-8"))

            if not sys.stdin.isatty():
                # The exam feeds complete Python files through stdin. Keep their
                # blank lines inside compound statements instead of treating
                # them as interactive block terminators.
                code = sys.stdin.read()
                if code.strip():
                    message = {"code": code, "symbol": "exec"}
                    control.sendall(
                        (json.dumps(message) + "\n").encode("utf-8")
                    )
                    await self._wait_return_code(
                        control, mcp_conn, mcp_reader, worker, container_name,
                        mcp_client
                    )
                    try:
                        answer = final_answer_listener.recv(200_000).decode("utf-8")
                    except (BlockingIOError, UnicodeDecodeError):
                        answer = None
                    if answer is not None:
                        print(f"final_answer: {answer}")
                return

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
                message = {"code": code, "symbol": "single"}
                control.sendall(
                    (json.dumps(message) + "\n").encode("utf-8")
                )
                await self._wait_return_code(
                    control, mcp_conn, mcp_reader, worker, container_name,
                    mcp_client
                )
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
            if mcp_reader is not None:
                mcp_reader.close()
            if mcp_conn is not None:
                mcp_conn.close()
            if final_answer_listener is not None:
                final_answer_listener.close()
            control_listener.close()
            if worker is not None:
                self.container.stop_interactive(worker, container_name)
            temporary_directory.cleanup()
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)

    async def _wait_return_code(
        self,
        control: socket.socket,
        mcp_conn: socket.socket,
        mcp_reader,
        worker: subprocess.Popen[bytes],
        container_name: str,
        mcp_client: Client | None,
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
            if time.monotonic() - runtime > self.timeout:
                self.container.stop_interactive(
                    worker, container_name, force=True
                )
                raise SandboxError(
                    f"Execution timed out after {self.timeout}s; "
                    "output shown above is partial."
                )

            readable, _, _ = select.select([control, mcp_conn], [], [], 0.1)

            if mcp_conn in readable:
                request_line = mcp_reader.readline()
                if not request_line:
                    raise RuntimeError("Sandbox worker closed its MCP socket.")
                request = json.loads(request_line)
                tool_started = time.monotonic()
                response = await self._call_mcp_tool(mcp_client, request)
                runtime += time.monotonic() - tool_started
                mcp_conn.sendall(
                    (json.dumps(response, default=str) + "\n").encode("utf-8")
                )
                continue

            if control not in readable:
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

    @staticmethod
    async def _call_mcp_tool(client: Client | None, request: dict) -> dict:
        """Bridge a tool, resource, or prompt request to the MCP client."""
        request_id = request.get("id")
        try:
            if client is None:
                raise RuntimeError("No MCP server is connected.")
            operation = request.get("operation", "tool")
            if operation == "tool":
                result = await client.call_tool(
                    request["tool"], request.get("arguments", {})
                )
                if getattr(result, "is_error", False):
                    raise RuntimeError(str(result))
                value = getattr(result, "data", None)
                if value is None:
                    value = getattr(result, "structuredContent", None)
                if value is None:
                    blocks = getattr(result, "content", []) or []
                    value = "\n".join(
                        block.text for block in blocks
                        if isinstance(getattr(block, "text", None), str)
                    )
            elif operation == "read_resource":
                value = await client.read_resource(request["uri"])
            elif operation == "get_prompt":
                value = await client.get_prompt(
                    request["name"], request.get("arguments", {})
                )
            else:
                raise ValueError(f"Unknown MCP operation: {operation}")

            return {
                "id": request_id,
                "ok": True,
                "result": _limit_mcp_output(value),
            }
        except Exception as exc:
            return {
                "id": request_id,
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def execute(self, code: str) -> subprocess.CalledProcessError | subprocess.CompletedProcess:
        """
        Execute code in a sandboxed Python environment.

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

        except subprocess.TimeoutExpired as err:
            def partial_output(value: str | bytes | None) -> str:
                if isinstance(value, bytes):
                    return value.decode("utf-8", errors="replace")
                return value or ""

            stdout = partial_output(err.stdout)
            stderr = partial_output(err.stderr)
            message = f"Execution timed out after {self.timeout}s; output is partial."
            if stdout:
                message += f"\nPartial stdout:\n{stdout}"
            if stderr:
                message += f"\nPartial stderr:\n{stderr}"
            raise SandboxError(message) from err
        except subprocess.CalledProcessError as err:
            return err

        return result


def parse_args() -> tuple[SandboxConfig, Mode | None]:
    """Parse the optional config file and MCP connection options.

    Returns:
        A sandbox configuration and optional MCP connection mode.
    """
    parser = argparse.ArgumentParser(
        description="CLI tool for sandbox"
    )

    parser.add_argument(
        "template",
        nargs="?",
        type=Path,
        default=None,
        help="path to the sandbox configuration JSON file"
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

    args = parser.parse_args()

    if args.mcp_server is not None and args.mcp_stdio is not None:
        raise SandboxError("You can't use stdio + http mode for MCP!")

    mode = None
    if args.mcp_server is not None:
        if not bool(urlparse(args.mcp_server).netloc):
            raise ValueError(f"{args.mcp_server} is not valid for mcp server!")
        mode = Mode("SERVER", args.mcp_server)

    if args.mcp_stdio is not None:
        mode = Mode("STDIO", args.mcp_stdio)

    if args.template:
        print(f"Loading {args.template}...")
        config = load_json_template(args.template)
        if config is not None:
            return config, mode

    if args.template:
        print("Fallback with default config")
    else:
        print("Running sandbox's REPL with default config.")

    return SandboxConfig(), mode


async def async_main() -> None:
    """Main function for uv run sandbox command."""
    try:
        args = parse_args()
    except (ValueError, SandboxError) as err:
        print(err)
        return

    config, mode = args
    sandbox = Sandbox(config, mode)
    try:
        if mode is None:
            await sandbox.setup_tools(None)
            sandbox.print_tools()
            await sandbox.repl()
        else:
            async with Client(mode.transport) as mcp_client:
                await sandbox.setup_tools(mcp_client)
                sandbox.print_tools()
                await sandbox.repl(mcp_client)
    except Exception as e:
        print(e)


def main():
    try:
        asyncio.run(async_main())
    except BaseException as err:
        print(err)
