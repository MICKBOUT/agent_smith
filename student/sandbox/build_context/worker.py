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

SOCKET_PATH = "/run/sandbox-control/sandbox.sock"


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
    control.connect(SOCKET_PATH)

    try:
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
