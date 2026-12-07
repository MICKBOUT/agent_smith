import inspect
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

import mcp_tools_mbpp
from common.models import SandboxConfig
from common.utils.misc import sanitizeImport


def test_sanitize_import_returns_module_names():
    assert sanitizeImport([
        "import math",
        "import collections.abc as abc",
        "from itertools import chain",
        "from math import ceil, floor",
    ]) == ["math", "collections.abc", "itertools"]


def test_run_tests_has_subject_signature_and_loads_imports():
    assert list(inspect.signature(mcp_tools_mbpp.run_tests).parameters) == [
        "code",
        "test_list",
    ]

    imports = ["import math"]
    sandbox_result = SimpleNamespace(
        returncode=0,
        stdout="",
        stderr="",
        final_answer=None,
    )
    with patch.dict(os.environ, {"MBPP_TEST_IMPORTS": json.dumps(imports)}):
        with patch.object(mcp_tools_mbpp, "sandbox", None):
            with patch.object(mcp_tools_mbpp, "Sandbox") as sandbox_class:
                sandbox_class.return_value.authorized_imports = ["math"]
                sandbox_class.return_value.execute.return_value = sandbox_result

                result = json.loads(
                    mcp_tools_mbpp.run_tests(
                        "def area(radius): return math.pi * radius ** 2",
                        ["assert area(1) > 3"],
                    )
                )

    sandbox_class.assert_called_once_with(
        SandboxConfig(authorized_imports=["math"])
    )
    sandbox_class.return_value.execute.assert_called_once_with(
        "import math\n"
        "def area(radius): return math.pi * radius ** 2\n"
        "assert area(1) > 3"
    )
    assert result["success"] is True
