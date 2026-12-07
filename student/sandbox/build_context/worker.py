"""
Child process file executed with Docker.
Parse lines from stdin and execute in with custom rules.
"""

import json
import codeop
import sys
import socket
import subprocess
import resource
from itertools import count

from sandbox_utils import get_new_namespace  # type: ignore

CONTROL_SOCKET_PATH = "/run/sandbox-control/sandbox.sock"
MCP_SOCKET_PATH = "/run/sandbox-control/mcp.sock"


def make_mcp_wrapper(tool_info: dict, mcp_sock: socket.socket, reader, request_ids):
    name = tool_info["name"]

    def wrapper(**kwargs):
        request_id = next(request_ids)
        request = {
            "id": request_id,
            "tool": name,
            "arguments": kwargs,
        }
        mcp_sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
        response_line = reader.readline()
        if not response_line:
            raise RuntimeError("The sandbox host closed the MCP connection.")
        response = json.loads(response_line)
        if response.get("id") != request_id:
            raise RuntimeError("MCP response did not match the request.")
        if not response.get("ok"):
            raise Exception(response.get("error", "MCP tool call failed"))
        return response.get("result")

    wrapper.__name__ = name
    wrapper.__doc__ = (
        f"{tool_info.get('description', '')}\n"
        f"Parameters: {json.dumps(tool_info.get('inputSchema', {}))}"
    )
    return wrapper


def main() -> None:
    """
    Main execution line for the REPL worker.
    """

    subprocess.run("mkdir -p /testbed; mkdir -p /tmp/agent", shell=True)

    if len(sys.argv) > 1:
        authorized_imports = sys.argv[1].split()
        if len(sys.argv) > 2 and sys.argv[2] == "--single":
            final_answer_socket = sys.argv[3] if len(sys.argv) > 3 else None
            memory_index = 4
        else:
            final_answer_socket = sys.argv[2] if len(sys.argv) > 2 else None
            memory_index = 3
        if len(sys.argv) > memory_index:
            memory_bytes = int(sys.argv[memory_index]) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        namespace = get_new_namespace(
            authorized_imports,
            final_answer_socket,
            exit_after_final_answer=len(sys.argv) > 2 and sys.argv[2] == "--single",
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
            manual_lines = ["Connected MCP tools:"]
            for tool_info in tool_infos:
                manual_lines.append(
                    f"- {tool_info['name']}: {tool_info.get('description', '')} "
                    f"Parameters: {json.dumps(tool_info.get('inputSchema', {}))}"
                )
                namespace[tool_info["name"]] = make_mcp_wrapper(
                    tool_info, mcp_sock, mcp_reader, request_ids
                )
            namespace["sandbox_manual"] = "\n".join(manual_lines)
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
