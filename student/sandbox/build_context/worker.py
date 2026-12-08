"""
Child process file executed with Docker.
Parse lines from stdin and execute in with custom rules.
"""

import codeop
import json
import os
import resource
import socket
import sys
from itertools import count
from pathlib import Path

from sandbox_utils import get_new_namespace  # type: ignore

CONTROL_SOCKET_PATH = "/run/sandbox-control/sandbox.sock"
MCP_SOCKET_PATH = "/run/sandbox-control/mcp.sock"


def send_mcp_request(mcp_sock, reader, request_ids, operation, **fields):
    request_id = next(request_ids)
    request = {"id": request_id, "operation": operation, **fields}
    mcp_sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
    response_line = reader.readline()
    if not response_line:
        raise RuntimeError("The sandbox host closed the MCP connection.")
    response = json.loads(response_line)
    if response.get("id") != request_id:
        raise RuntimeError("MCP response did not match the request.")
    if not response.get("ok"):
        raise RuntimeError(response.get("error", "MCP request failed"))
    return response.get("result")


def make_mcp_wrapper(tool_info: dict, mcp_sock: socket.socket, reader, request_ids):
    name = tool_info["name"]
    parameter_names = list(
        (tool_info.get("inputSchema") or {}).get("properties", {})
    )

    def wrapper(*args, **kwargs):
        if len(args) > len(parameter_names):
            raise TypeError(
                f"{name}() takes at most {len(parameter_names)} positional "
                f"arguments ({len(args)} given)"
            )
        arguments = dict(zip(parameter_names, args))
        duplicate_arguments = arguments.keys() & kwargs.keys()
        if duplicate_arguments:
            names = ", ".join(sorted(duplicate_arguments))
            raise TypeError(f"{name}() got multiple values for {names}")
        arguments.update(kwargs)
        return send_mcp_request(
            mcp_sock, reader, request_ids, "tool",
            tool=name, arguments=arguments,
        )

    wrapper.__name__ = name
    wrapper.__doc__ = (
        f"{tool_info.get('description', '')}\n"
        f"Parameters: {json.dumps(tool_info.get('inputSchema', {}))}"
    )
    return wrapper


def main() -> None:
    """Run the sandbox worker in single-run or interactive mode."""

    if len(sys.argv) > 1:
        authorized_imports = sys.argv[1].split()
        if len(sys.argv) > 2 and sys.argv[2] == "--single":
            final_answer_socket = sys.argv[3] if len(sys.argv) > 3 else None
            memory_index = 4
            directories_index = 5
        else:
            final_answer_socket = sys.argv[2] if len(sys.argv) > 2 else None
            memory_index = 3
            directories_index = 4
        allowed_directories = (
            json.loads(sys.argv[directories_index])
            if len(sys.argv) > directories_index
            else []
        )
        if len(sys.argv) > memory_index:
            memory_bytes = int(sys.argv[memory_index]) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        for directory in allowed_directories:
            Path(directory).mkdir(parents=True, exist_ok=True)
        if allowed_directories:
            os.chdir(allowed_directories[0])
        namespace = get_new_namespace(
            authorized_imports,
            final_answer_socket,
            exit_after_final_answer=len(sys.argv) > 2 and sys.argv[2] == "--single",
            allowed_directories=allowed_directories,
        )
    else:
        return

    if len(sys.argv) > 2 and sys.argv[2] == "--single":
        code = sys.stdin.read()
        exec(code, namespace, namespace)
        return

    control = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    control.connect(CONTROL_SOCKET_PATH)

    mcp_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    mcp_sock.connect(MCP_SOCKET_PATH)

    try:
        mcp_reader = mcp_sock.makefile("r", encoding="utf-8")
        init_line = mcp_reader.readline()
        if init_line:
            init_data = json.loads(init_line)
            request_ids = count(1)
            tool_infos = init_data.get("tools", [])
            resources = init_data.get("resources", [])
            resource_templates = init_data.get("resource_templates", [])
            prompts = init_data.get("prompts", [])
            for tool_info in tool_infos:
                namespace[tool_info["name"]] = make_mcp_wrapper(
                    tool_info, mcp_sock, mcp_reader, request_ids
                )

            namespace["mcp_resources"] = resources
            namespace["mcp_resource_templates"] = resource_templates
            namespace["mcp_prompts"] = prompts
            namespace["list_mcp_resources"] = lambda: resources
            namespace["list_mcp_resource_templates"] = lambda: resource_templates
            namespace["list_mcp_prompts"] = lambda: prompts

            def read_mcp_resource(uri: str):
                return send_mcp_request(
                    mcp_sock, mcp_reader, request_ids,
                    "read_resource", uri=uri,
                )

            def get_mcp_prompt(name: str, arguments: dict | None = None):
                return send_mcp_request(
                    mcp_sock, mcp_reader, request_ids,
                    "get_prompt", name=name, arguments=arguments or {},
                )

            namespace["read_mcp_resource"] = read_mcp_resource
            namespace["get_mcp_prompt"] = get_mcp_prompt
            namespace["sandbox_manual"] = init_data.get("manual", "")
        reader = control.makefile("r", encoding="utf-8")
        try:
            while True:
                message = reader.readline()
                if message == "":
                    return
                payload = json.loads(message)
                if isinstance(payload, dict):
                    code = payload["code"]
                    symbol = payload.get("symbol", "single")
                else:
                    code = payload
                    symbol = "single"
                try:
                    compiled = codeop.compile_command(
                        code, filename="<sandbox>", symbol=symbol
                    )
                    if compiled is None:
                        raise SyntaxError("incomplete interactive input")
                    exec(
                        compiled,
                        namespace,
                        namespace,
                    )
                except (KeyboardInterrupt, SystemExit) as error:
                    print(f"{type(error).__name__}: {error}", file=sys.stderr)
                    control.sendall(b"\x01")
                    raise
                except Exception as error:
                    print(f"{type(error).__name__}: {error}", file=sys.stderr)
                    control.sendall(b"\x01")
                else:
                    control.sendall(b"\x00")

        finally:
            reader.close()
            mcp_reader.close()
    finally:
        control.close()


if __name__ == "__main__":
    main()
