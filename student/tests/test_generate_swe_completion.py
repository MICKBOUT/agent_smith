import json
import subprocess
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from common.generate import GenerateSwe, _mcp_exit_code
from common.models import LLmGenerationOutput


PATCH = "diff --git a/example.py b/example.py\n"


class FakeClient:
    def __init__(self, patch_text: str, exit_code: int):
        self.patch_text = patch_text
        self.exit_code = exit_code
        self.calls: list[str] = []

    async def call_tool(self, name: str, arguments: dict[str, object]):
        del arguments
        self.calls.append(name)
        if name == "get_patch":
            return SimpleNamespace(data=self.patch_text, is_error=False)
        if name == "run_tests":
            return SimpleNamespace(
                data=("evaluation output", "", self.exit_code),
                is_error=False,
            )
        raise AssertionError(f"Unexpected tool call: {name}")


class FakeChat:
    def __init__(self):
        self.code_extraction_warning = None
        self.messages: list[dict[str, str]] = []
        self.llm_provider = SimpleNamespace(URL="https://example.test", MODEL_NAME="test")

    def generate(self, timeout: float) -> LLmGenerationOutput:
        del timeout
        return LLmGenerationOutput(
            response="print('change complete')",
            input_tokens=1,
            output_tokens=1,
            sandbox_input="print('change complete')",
        )

    def _count_request_tokens(self, messages: list[dict[str, str]]) -> int:
        del messages
        return 0


class GenerateSweCompletionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.generator = object.__new__(GenerateSwe)
        self.generator.last_auto_checked_patch = None
        self.generator.solution = ""
        self.generator.completed = False
        self.generator.error = None

    async def test_passing_evaluation_submits_patch_and_completes(self):
        client = FakeClient(PATCH, 0)
        submission = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=f"final_answer: {json.dumps(PATCH)}\n",
            stderr="",
        )

        with patch.object(self.generator, "_run_sandbox", return_value=submission) as run:
            result = await self.generator._auto_finalize_verified_patch(
                client,
                60,
                time.monotonic(),
            )

        self.assertIn("evaluation passed", result)
        self.assertTrue(self.generator.completed)
        self.assertEqual(self.generator.solution, PATCH)
        self.assertEqual(client.calls, ["get_patch", "run_tests"])
        run.assert_called_once_with(f"final_answer({PATCH!r})", unittest.mock.ANY)

        self.assertIsNone(
            await self.generator._auto_finalize_verified_patch(
                client,
                60,
                time.monotonic(),
            )
        )
        self.assertEqual(client.calls, ["get_patch", "run_tests", "get_patch"])

    async def test_failed_evaluation_does_not_submit_patch(self):
        client = FakeClient(PATCH, 1)

        with patch.object(self.generator, "_run_sandbox") as run:
            result = await self.generator._auto_finalize_verified_patch(
                client,
                60,
                time.monotonic(),
            )

        self.assertIn("evaluation failed", result)
        self.assertFalse(self.generator.completed)
        self.assertEqual(self.generator.solution, "")
        run.assert_not_called()

    async def test_run_step_stops_after_verified_patch_is_submitted(self):
        self.generator.tools = []
        self.generator.steps = []
        self.generator.consecutive_generation_errors = 0
        client = FakeClient(PATCH, 0)
        sandbox_results = [
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="change complete\n",
                stderr="",
            ),
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=f"final_answer: {json.dumps(PATCH)}\n",
                stderr="",
            ),
        ]

        with patch.object(
            self.generator,
            "_run_sandbox",
            side_effect=sandbox_results,
        ):
            should_stop = await self.generator.run_step(
                FakeChat(),
                client,
                1,
                60,
                time.monotonic(),
            )

        self.assertTrue(should_stop)
        self.assertTrue(self.generator.completed)
        self.assertEqual(self.generator.solution, PATCH)
        self.assertEqual(client.calls, ["get_patch", "run_tests"])
        self.assertEqual(len(self.generator.steps), 1)

    def test_reads_exit_code_from_typed_tool_result(self):
        self.assertEqual(
            _mcp_exit_code(
                SimpleNamespace(data=("stdout", "stderr", 0), is_error=False)
            ),
            0,
        )
        self.assertIsNone(
            _mcp_exit_code(
                SimpleNamespace(data=("stdout", "stderr", "0"), is_error=False)
            )
        )


if __name__ == "__main__":
    unittest.main()
