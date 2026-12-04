"""
Child process file executed with Docker.
Parse lines from stdin and execute in with custom rules.
"""

import json
import codeop
import sys
import socket
import subprocess

from sandbox_utils import get_new_namespace  # type: ignore

CONTROL_SOCKET_PATH = "/run/sandbox-control/sandbox.sock"
MCP_SOCKET_PATH = "/run/sandbox-control/mcp.sock"


def make_mcp_wrapper(tool_info: dict, mcp_sock: socket.socket):
    name = tool_info["name"]

    def wrapper(**kwargs):
        # Mock temporaire pour vérifier l'injection aujourd'hui
        print(f"[MCP MOCK] Appel de '{name}' avec kwargs={kwargs}")
        return {"mock_tool": name, "received_kwargs": kwargs}

    wrapper.__name__ = name
    wrapper.__doc__ = tool_info.get("description", "")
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
        else:
            final_answer_socket = sys.argv[2] if len(sys.argv) > 2 else None
        namespace = get_new_namespace(authorized_imports, final_answer_socket)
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
        with mcp_sock.makefile("r", encoding="utf-8") as mcp_reader:
            init_line = mcp_reader.readline()
            if init_line:
                init_data = json.loads(init_line)
                for tool_info in init_data.get("tools", []):
                    namespace[tool_info["name"]] = make_mcp_wrapper(
                        tool_info, mcp_sock
                    )
        reader = control.makefile("r", encoding="utf-8")
        try:
            while True:
                message = reader.readline()
                if message == "":
                    return
                code = json.loads(message)
                try:
                    compiled = codeop.compile_command(
                        code, filename="<sandbox>", symbol="single"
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
    finally:
        control.close()


if __name__ == "__main__":
    main()
