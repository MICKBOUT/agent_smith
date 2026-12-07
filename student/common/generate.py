import os
import sys
import time
import json
from pathlib import Path
from typing import Any, Generic, TypeVar
from abc import ABC, abstractmethod

import fastmcp
from fastmcp.client.transports import StdioTransport

from common.api import ChatApiMbpp, ChatApiSwe
from common.config import (
    GENERATION_TIMEOUT_MBPP, GENERATION_TIMEOUT_SWE,
    MAX_ITERATION_MBPP, MAX_ITERATION_SWE, SYSTEM_PROMPT_MBPP, SYSTEM_PROMPT_SWE,
    Provider
)
from common.models import (
    LLmGenerationOutput,
    StepMetrics,
    NoneMessageError,
    NoCodeBlockFound,
    SolutionOutput,
    MBPPTaskInput,
    SWEBenchTaskInput
)


TaskInput = TypeVar("TaskInput", SWEBenchTaskInput, MBPPTaskInput)
ChatClient = TypeVar("ChatClient", ChatApiMbpp, ChatApiSwe)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _mcp_result_text(result: Any) -> str:
    """Convert FastMCP's typed result into text for the model conversation."""
    data = getattr(result, "data", None)
    if data is not None:
        return data if isinstance(data, str) else json.dumps(data, default=str)

    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return json.dumps(structured, default=str)

    blocks = getattr(result, "content", None) or []
    return "\n".join(
        block.text if isinstance(getattr(block, "text", None), str) else str(block)
        for block in blocks
    )


class Generate(ABC, Generic[TaskInput, ChatClient]):
    MAX_ITERATION: int
    GENERATION_TIMEOUT: int
    SYSTEM_PROMPT: str
    BENCHMARK: str
    ITERATION_LIMIT_ERROR: str

    def __init__(self, question: TaskInput, transport: Any, task_id: str):
        self.question: TaskInput = question
        self.task_id = task_id
        self.solution = ""
        self.completed = False
        self.steps: list[StepMetrics] = []
        self.error: str | None = None
        self.iterations = 0
        self.transport = transport

    @abstractmethod
    def create_chat(self, provider: Provider) -> ChatClient:
        raise NotImplementedError

    async def load_tools(self, client: Any) -> None:
        return None

    @abstractmethod
    async def run_step(
        self,
        chat: ChatClient,
        client: Any,
        iteration: int,
        remaining: float,
        request_started: float,
    ) -> bool:
        raise NotImplementedError

    async def finalize(self, client: Any) -> None:
        return None

    def record_step(
        self,
        chat: ChatClient,
        generated: LLmGenerationOutput,
        iteration: int,
        request_time_ms: float,
        sandbox_output: str = "",
        *,
        llm_output: str | None = None,
        sandbox_input: str | None = None,
    ) -> None:
        action = generated.response or ""
        self.steps.append(StepMetrics(
            step=iteration,
            input_tokens=generated.input_tokens,
            output_tokens=generated.output_tokens,
            request_time_ms=request_time_ms,
            api_url=chat.llm_provider.URL,
            model_name=chat.llm_provider.MODEL_NAME,
            llm_output=llm_output if llm_output is not None else action,
            sandbox_input=(
                sandbox_input
                if sandbox_input is not None
                else generated.sandbox_input
            ),
            sandbox_output=sandbox_output,
            retries=generated.retries,
        ))

    def build_solution(self, chat: ChatClient | None, total_time: float) -> SolutionOutput:
        return SolutionOutput(
            task_id=self.task_id,
            benchmark=self.BENCHMARK,
            success=self.completed and bool(self.solution),
            solution=self.solution,
            iterations=self.iterations,
            total_requests=chat.total_requests if chat else 0,
            total_input_tokens=chat.total_input_tokens if chat else 0,
            total_output_tokens=chat.total_output_tokens if chat else 0,
            total_time_seconds=total_time,
            steps=self.steps,
            system_prompt=self.SYSTEM_PROMPT,
            error=self.error,
        )

    async def run(
        self,
        provider: Provider,
    ) -> SolutionOutput:
        client = fastmcp.Client(self.transport)
        start_time = time.monotonic()
        chat = None

        try:
            async with client:
                await self.load_tools(client)
                chat = self.create_chat(provider)
                deadline = start_time + self.GENERATION_TIMEOUT

                for iteration in range(1, self.MAX_ITERATION + 1):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self.error = "Generation timed out"
                        break

                    self.iterations = iteration
                    request_started = time.monotonic()
                    try:
                        should_stop = await self.run_step(
                            chat, client, iteration, remaining, request_started
                        )
                    except Exception as exc:
                        self.error = (
                            f"{self.BENCHMARK} step {iteration} failed: "
                            f"{type(exc).__name__}: {exc}"
                        )
                        self.record_step(
                            chat,
                            LLmGenerationOutput(
                                response=chat.last_response,
                                input_tokens=chat.last_input_tokens,
                                output_tokens=chat.last_output_tokens,
                                retries=chat.last_retries,
                                sandbox_input="",
                            ),
                            iteration,
                            (time.monotonic() - request_started) * 1000,
                            self.error,
                        )
                        break

                    if should_stop:
                        break
                else:
                    self.error = self.ITERATION_LIMIT_ERROR

                try:
                    await self.finalize(client)
                except Exception as exc:
                    if not self.error:
                        self.error = f"Could not finalize solution: {type(exc).__name__}: {exc}"
        except Exception as exc:
            if not self.error:
                self.error = f"{self.BENCHMARK} run failed: {type(exc).__name__}: {exc}"

        return self.build_solution(chat, time.monotonic() - start_time)


class GenerateSwe(Generate[SWEBenchTaskInput, ChatApiSwe]):
    MAX_ITERATION = MAX_ITERATION_SWE
    GENERATION_TIMEOUT = GENERATION_TIMEOUT_SWE
    SYSTEM_PROMPT = SYSTEM_PROMPT_SWE
    BENCHMARK = "swebench"
    ITERATION_LIMIT_ERROR = "Maximum SWE-bench iterations reached without retrieving a patch"

    def __init__(self, question: SWEBenchTaskInput, testbed_path: Path):
        self.tools: list[dict[str, Any]] = []
        transport = StdioTransport(
            command=sys.executable,
            args=[str(PROJECT_ROOT / "mcp_tools_swebench.py")],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "TESTBED_PATH": str(testbed_path),
                "SWEBENCH_IMAGE": question.docker_image,
                "SWEBENCH_EVAL_SCRIPT": question.eval_script,
            },
        )
        super().__init__(question, transport, question.instance_id)

    def create_chat(self, provider: Provider) -> ChatApiSwe:
        return ChatApiSwe(self.question, provider, self.tools)

    async def load_tools(self, client: Any) -> None:
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.input_schema,
                },
            }
            for tool in await client.list_tools()
        ]

    async def run_step(
        self,
        chat: ChatApiSwe,
        client: Any,
        iteration: int,
        remaining: float,
        request_started: float,
    ) -> bool:
        generated = chat.generate(timeout=remaining)
        request_time_ms = (time.monotonic() - request_started) * 1000
        tool_observations: list[str] = []

        if generated.tool_calls:
            chat.messages.append({
                "role": "assistant",
                "content": generated.response or None,
                "tool_calls": generated.tool_calls,
            })

            for call in generated.tool_calls:
                function = call.get("function") or {}
                if not isinstance(function, dict):
                    function = {}
                try:
                    name = function["name"]
                    arguments = function.get("arguments", "{}")
                    if isinstance(arguments, str):
                        arguments = json.loads(arguments)
                    result = await client.call_tool(name, arguments)
                    result_text = _mcp_result_text(result)
                    if getattr(result, "is_error", False):
                        result_text = f"Tool error: {result_text}"
                except Exception as tool_exc:
                    result = None
                    name = function.get("name", "unknown")
                    result_text = (
                        f"Tool error: {type(tool_exc).__name__}: {tool_exc}. "
                        "This tool call failed; do not repeat the same invalid "
                        "arguments. Inspect the repository root and retry with "
                        "an existing path."
                    )

                chat.messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": result_text,
                })
                tool_observations.append(f"{name}: {result_text}")

                if name == "get_patch":
                    if result is not None and not getattr(result, "is_error", False) and result_text and not result_text.startswith("git diff failed"):
                        self.solution, self.completed, self.error = result_text, True, None
                    else:
                        self.error = result_text or "get_patch returned an empty patch"
        else:
            chat.messages.append({"role": "assistant", "content": generated.response})
            chat.messages.append({
                "role": "user",
                "content": "Please use the available MCP function tools to inspect or change the repository. When done, call get_patch.",
            })
            tool_observations.append("Model response did not contain a tool call.")

        action_record = (
            json.dumps(generated.tool_calls, ensure_ascii=False)
            if generated.tool_calls
            else generated.response or "No tool call returned by model"
        )
        self.record_step(
            chat,
            generated,
            iteration,
            request_time_ms,
            "\n".join(tool_observations),
            llm_output=generated.response or action_record,
            sandbox_input=action_record,
        )
        return self.completed or bool(self.error)

    async def finalize(self, client: Any) -> None:
        if self.completed:
            return

        try:
            patch_result = await client.call_tool("get_patch", {})
            patch_text = _mcp_result_text(patch_result)
            if (
                not getattr(patch_result, "is_error", False)
                and patch_text
                and not patch_text.startswith("git diff failed")
            ):
                self.solution = patch_text
                self.completed = True
                self.error = None
            elif not self.error:
                self.error = patch_text or "No repository changes were produced"
        except Exception as exc:
            if not self.error:
                self.error = (
                    f"Could not retrieve final patch: {type(exc).__name__}: {exc}"
                )


class GenerateMbpp(Generate[MBPPTaskInput, ChatApiMbpp]):
    MAX_ITERATION = MAX_ITERATION_MBPP
    GENERATION_TIMEOUT = GENERATION_TIMEOUT_MBPP
    SYSTEM_PROMPT = SYSTEM_PROMPT_MBPP
    BENCHMARK = "mbpp"
    ITERATION_LIMIT_ERROR = "Maximum MBPP iterations reached without submitting a solution"

    def __init__(self, question: MBPPTaskInput):
        transport = StdioTransport(
            command=sys.executable,
            args=[str(PROJECT_ROOT / "mcp_tools_mbpp.py")],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "MBPP_TEST_IMPORTS": json.dumps(question.test_imports),
            },
        )
        super().__init__(question, transport, str(question.task_id))

    def create_chat(self, provider: Provider) -> ChatApiMbpp:
        return ChatApiMbpp(self.question, provider)

    async def run_step(
        self,
        chat: ChatApiMbpp,
        client: Any,
        iteration: int,
        remaining: float,
        request_started: float,
    ) -> bool:
        try:
            generated = chat.generate(timeout=remaining)
        except (NoneMessageError, NoCodeBlockFound) as exc:
            request_time_ms = (time.monotonic() - request_started) * 1000
            self.error = str(exc)
            self.record_step(
                chat,
                LLmGenerationOutput(
                    response=chat.last_response,
                    input_tokens=chat.last_input_tokens,
                    output_tokens=chat.last_output_tokens,
                    retries=chat.last_retries,
                    sandbox_input="",
                ),
                iteration,
                request_time_ms,
                self.error,
            )
            chat.add_log_default_error(self.error)
            return False

        request_time_ms = (time.monotonic() - request_started) * 1000
        chat.messages.append({
            "role": "assistant",
            "content": generated.response,
        })
        sandbox_result = await client.call_tool(
            "run_tests",
            {
                "code": generated.code,
                "test_list": self.question.test_list,
            },
        )
        if getattr(sandbox_result, "is_error", False):
            output = _mcp_result_text(sandbox_result)
            chat.add_log_sandbox_error(output)
            self.error = output
            self.record_step(chat, generated, iteration, request_time_ms, output)
            return False

        try:
            tool_result = json.loads(_mcp_result_text(sandbox_result))
            output = str(tool_result["output"])
            success = bool(tool_result["success"])
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            output = f"Invalid run_tests response: {exc}"
            chat.add_log_sandbox_error(output)
            self.error = output
            self.record_step(chat, generated, iteration, request_time_ms, output)
            return False

        self.record_step(
            chat,
            generated,
            iteration,
            request_time_ms,
            output,
        )

        final_answer = tool_result.get("final_answer")
        if isinstance(final_answer, str) and final_answer:
            self.solution = final_answer
            self.completed = True
            self.error = None
            return True

        if success:
            self.error = None
            chat.add_log_success(output)
        else:
            self.error = output
            chat.add_log_sandbox_error(output)
        return False
