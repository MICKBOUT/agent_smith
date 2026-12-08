import asyncio
import json
import time
from types import SimpleNamespace

from common.api.openai_api_swe import ChatApiSwe
from common.generate import GenerateSwe
from common.models import (
    LLmGenerationOutput,
    NoCodeBlockFound,
    NoneMessageError,
    SWEBenchTaskInput,
)


def _task() -> SWEBenchTaskInput:
    return SWEBenchTaskInput(
        instance_id="example__repo-1",
        problem_statement="Fix the example bug.",
        docker_image="example:latest",
        eval_script="pytest",
    )


class _FakeChat:
    llm_provider = SimpleNamespace(URL="https://example.test/v1", MODEL_NAME="test")
    total_requests = 1
    total_input_tokens = 1
    total_output_tokens = 1
    last_response = ""
    last_input_tokens = 1
    last_output_tokens = 1
    last_retries = 0
    code_extraction_warning = None

    def __init__(self):
        self.messages = []

    def generate(self, timeout):
        return LLmGenerationOutput(
            response="I will inspect and fix the bug.",
            code="final_answer(get_patch())",
            input_tokens=1,
            output_tokens=1,
            sandbox_input="final_answer(get_patch())",
        )

    def add_log_default_error(self, message):
        self.messages.append({"role": "system", "content": message})


def test_swe_step_executes_code_and_captures_final_patch(tmp_path, monkeypatch):
    agent = GenerateSwe(_task(), tmp_path)
    chat = _FakeChat()
    patch = "diff --git a/example.py b/example.py\n+fixed\n"
    monkeypatch.setattr(
        agent,
        "_run_sandbox",
        lambda code, remaining: SimpleNamespace(
            stdout=f"final_answer: {json.dumps(patch)}\ntool output\n",
            stderr="",
            returncode=0,
        ),
    )

    completed = asyncio.run(
        agent.run_step(chat, None, 1, 60, time.monotonic())
    )

    assert completed is True
    assert agent.solution == patch
    assert agent.completed is True
    assert agent.steps[0].sandbox_input == "final_answer(get_patch())"
    assert "tool output" in agent.steps[0].sandbox_output


def test_swe_step_reports_missing_code_and_can_continue(tmp_path):
    agent = GenerateSwe(_task(), tmp_path)
    chat = _FakeChat()

    def no_code(timeout):
        raise NoCodeBlockFound("No complete Python code block was found")

    chat.generate = no_code
    completed = asyncio.run(
        agent.run_step(chat, None, 1, 60, time.monotonic())
    )

    assert completed is False
    assert "No complete Python code block" in agent.steps[0].sandbox_output
    assert agent.steps[0].sandbox_input == ""


def test_native_tool_calls_are_converted_to_sandbox_python():
    chat = object.__new__(ChatApiSwe)
    chat.available_tool_names = {"read_file"}

    code = chat.tool_calls_to_code([{
        "function": {
            "name": "read_file",
            "arguments": '{"filepath": "/testbed/a.py", "start_line": 1, "end_line": 2}',
        },
    }])

    assert code == (
        "print(read_file(**{'filepath': '/testbed/a.py', "
        "'start_line': 1, 'end_line': 2}))"
    )


def test_swe_code_extractor_accepts_unclosed_provider_fence():
    response = "```python\nprint(read_file(filepath='/testbed/a.py'))\nend_code\n"

    assert ChatApiSwe.extract_code(response) == (
        "print(read_file(filepath='/testbed/a.py'))"
    )


def test_swe_notes_when_interpreting_an_unclosed_python_fence():
    chat = object.__new__(ChatApiSwe)
    chat.last_response = "```python\nprint(1)\nend_code"

    assert chat._get_sandbox_input("print(1)") == "print(1)"
    assert "unclosed" in chat.code_extraction_warning


def test_swe_code_extractor_combines_multiple_fences_in_order():
    response = (
        "```python\nprint('first')\n```"
        "```python\nprint('second')\n```"
    )
    chat = object.__new__(ChatApiSwe)
    chat.last_response = response

    code = ChatApiSwe.extract_code(response)

    assert code == "print('first')\n\nprint('second')"
    assert chat._get_sandbox_input(code) == code
    assert "Combined 2 Python blocks" in chat.code_extraction_warning


def test_swe_stops_after_consecutive_empty_model_responses(tmp_path):
    agent = GenerateSwe(_task(), tmp_path)
    chat = _FakeChat()

    def empty_response(timeout):
        raise NoneMessageError()

    chat.generate = empty_response
    results = [
        asyncio.run(agent.run_step(chat, None, step, 60, time.monotonic()))
        for step in range(1, 4)
    ]

    assert results == [False, False, True]
    assert len(agent.steps) == 3
    assert "3 consecutive invalid model responses" in agent.error
    assert len(chat.messages) == 1
    assert chat.messages[0]["role"] == "user"


def test_solution_records_the_dynamic_system_prompt(tmp_path):
    agent = GenerateSwe(_task(), tmp_path)
    chat = _FakeChat()
    chat.messages = [{
        "role": "system",
        "content": "SWE prompt including the connected MCP tool manual",
    }]

    solution = agent.build_solution(chat, 1)

    assert solution.system_prompt == chat.messages[0]["content"]
