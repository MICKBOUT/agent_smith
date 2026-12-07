"""MCP tools used by the MBPP agent."""

import json
import os
from fastmcp import FastMCP

from common.models import SandboxConfig, SandboxError
from sandbox.sandbox import Sandbox
from common.utils import sanitizeImport

mcp = FastMCP("MBPP tools")
sandbox: Sandbox | None = None


@mcp.tool
def run_tests(code: str, test_list: list[str]) -> str:
    """Run a candidate solution against MBPP assertion tests."""
    try:
        test_imports = json.loads(os.environ.get("MBPP_TEST_IMPORTS", "[]"))
    except json.JSONDecodeError as exc:
        raise ValueError("MBPP_TEST_IMPORTS must contain a JSON list") from exc
    if not isinstance(test_imports, list) or not all(
        isinstance(statement, str) for statement in test_imports
    ):
        raise ValueError("MBPP_TEST_IMPORTS must contain a JSON list of strings")

    program = "\n".join([*test_imports, code, *test_list])

    global sandbox
    if sandbox is None or sandbox.authorized_imports != sanitizeImport(test_imports):
        sandbox = Sandbox(SandboxConfig(
            authorized_imports=sanitizeImport(test_imports)
        ))
    try:
        result = None
        result = sandbox.execute(program)
        if result.returncode != 0:
            raise SandboxError(result.stderr)

    except SandboxError:
        return json.dumps({
            "success": False,
            "output": result.stderr if result else "SandBoxtime out",
            "final_answer": None
        })

    return json.dumps({
        "success": result.returncode == 0,
        "output": result.stdout or result.stderr,
        "final_answer": getattr(result, "final_answer", None),
    })


if __name__ == "__main__":
    mcp.run(transport="stdio")
