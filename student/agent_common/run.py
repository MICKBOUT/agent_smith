import time
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Generic, Optional, TypeVar
from abc import ABC, abstractmethod

import openai
import fastmcp
from fastmcp.client.transports import StdioTransport

from agent_common.api import ChatApiMbpp, ChatApiSwe
from agent_common.config import (
    GENERATION_TIMEOUT_MBPP, GENERATION_TIMEOUT_SWE,
    MAX_ITERATION_MBPP, MAX_ITERATION_SWE, SYSTEM_PROMPT_MBPP, SYSTEM_PROMPT_SWE,
    Provider, UserProvider
)

from agent_common.models import (
    LLmGenerationOutput,
    SolutionOutput,
    StepMetrics,
    NoneMessageError,
    NoCodeBlockFound,
    MBPPTaskInput,
    SWEBenchTaskInput,
)
from agent_common.utils import check_apikeys_available, load_mbpp_question, load_swe_question, getAPIkey
from agent_common.sandbox.swebench_repo import load_swebench_repository


TaskInput = TypeVar("TaskInput", SWEBenchTaskInput, MBPPTaskInput)
ChatApi = TypeVar("ChatApi", ChatApiMbpp, ChatApiSwe)
_PROVIDER_ERRORS = (
    openai.RateLimitError,
    openai.BadRequestError,
    openai.InternalServerError,
    openai.NotFoundError,
    openai.APITimeoutError,
)


def _write_solution(solution: SolutionOutput, output: str) -> None:
    try:
        with open(output, "w", encoding="utf-8") as output_file:
            json.dump(solution.model_dump(), output_file, indent=2)
    except (OSError, TypeError, ValueError) as exc:
        print(f"Error writing solution to '{output}': {exc}")


class chikibrrr:
    def __init__(self) -> None:
        self.provider_lst = check_apikeys_available()
        if not self.provider_lst:
            raise ValueError("No API keys are set as environment variables")

    @staticmethod
    def check_user_apikey(provider_url: str, model_name: str) -> Optional[Provider]:
        provider = UserProvider(provider_url, model_name)
        try:
            getAPIkey(provider)
            return provider
        except ValueError:
            pass
        return None

    def _addUserModel(self, model_name: str, provider_url: str) -> None:
        if model_name or provider_url:
            if not (model_name and provider_url):
                print("model_name and provider_url need to be set if you want to use a user set provider")
            else:
                provider = self.check_user_apikey(provider_url, model_name)
                if provider:
                    self.provider_lst.append(provider)

    def agent_mbpp(
        self,
        task_file: str = "../cache/mbpp_task.json",
        output: str = "../cache/mbpp_solution.json",
        model_name: str = "",
        provider_url: str = "",
    ) -> None:
        """Run MBPP"""

        self._addUserModel(model_name, provider_url)
        question = load_mbpp_question(task_file)

        solution = asyncio.run(GenerateMbpp(question).run(self.provider_lst))
        _write_solution(solution, output)

    def agent_swebench(
        self,
        task_file: str = "../cache/swebench_task.json",
        output: str = "../cache/swebench_solution.json",
        model_name: str = "",
        provider_url: str = "",
    ) -> None:
        self._addUserModel(model_name, provider_url)
        question = load_swe_question(task_file)

        with load_swebench_repository(question.docker_image) as testbed_path:
            solution = asyncio.run(
                GenerateSwe(question, testbed_path).run(self.provider_lst)
            )
        _write_solution(solution, output or "output.json")


async def _mcp_result_text(result: Any) -> str:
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


class Generate(ABC, Generic[TaskInput, ChatApi]):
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
        self.request_count = 0
        self.transport = transport

    @abstractmethod
    def getChat(self, provider: Provider) -> ChatApi:
        raise NotImplementedError

    async def genTools(self, client: Any) -> None:
        return None

    @abstractmethod
    async def tryGeneration(
        self,
        chat: ChatApi,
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
        chat: ChatApi,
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
            retries=0,
        ))

    def build_solution(self, chat: ChatApi, total_time: float) -> SolutionOutput:
        return SolutionOutput(
            task_id=self.task_id,
            benchmark=self.BENCHMARK,
            success=self.completed and bool(self.solution),
            solution=self.solution,
            iterations=len(self.steps),
            total_requests=self.request_count,
            total_input_tokens=chat.total_input_tokens,
            total_output_tokens=chat.total_output_tokens,
            total_time_seconds=total_time,
            steps=self.steps,
            system_prompt=self.SYSTEM_PROMPT,
            error=self.error,
        )

    async def run(
        self,
        provider_lst: list[Provider],
    ) -> SolutionOutput:
        client = fastmcp.Client(self.transport)
        start_time = time.monotonic()

        async with client:
            await self.genTools(client)
            chat = self.getChat(provider_lst[-1])
            deadline = start_time + self.GENERATION_TIMEOUT

            for iteration in range(1, self.MAX_ITERATION + 1):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.error = "Generation timed out"
                    break

                request_started = time.monotonic()
                self.request_count += 1
                try:
                    should_stop = await self.tryGeneration(
                        chat,
                        client,
                        iteration,
                        remaining,
                        request_started,
                    )
                except _PROVIDER_ERRORS as exc:
                    self.error = f"{type(exc).__name__}: {exc}"
                    if isinstance(exc, openai.NotFoundError):
                        print("[LOG]: Model not found; check the configured model name")
                    if len(provider_lst) > 1:
                        provider_lst.pop()
                        chat.setProvider(provider_lst[-1])
                        self.error = None
                        continue
                    break
                except Exception as exc:
                    self.error = (
                        f"{self.BENCHMARK} step {iteration} failed: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    break

                if should_stop:
                    break
            else:
                self.error = self.ITERATION_LIMIT_ERROR

            await self.finalize(client)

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
            },
        )
        super().__init__(question, transport, question.instance_id)

    def getChat(self, provider: Provider) -> ChatApiSwe:
        return ChatApiSwe(self.question, provider, self.tools)

    async def genTools(self, client: Any) -> None:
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

    async def tryGeneration(
        self,
        chat: ChatApiSwe,
        client: Any,
        iteration: int,
        remaining: float,
        request_started: float,
    ) -> bool:
        generated = chat.generateSandboxCode(timeout=remaining)
        request_time_ms = (time.monotonic() - request_started) * 1000
        tool_observations: list[str] = []

        if generated.tool_calls:
            chat.messages.append({
                "role": "assistant",
                "content": generated.response or None,
                "tool_calls": generated.tool_calls,
            })

            for call in generated.tool_calls:
                function = call["function"]
                arguments = function.get("arguments", "{}")
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                try:
                    result = await client.call_tool(function["name"], arguments)
                    result_text = await _mcp_result_text(result)
                    if getattr(result, "is_error", False):
                        result_text = f"Tool error: {result_text}"
                except Exception as tool_exc:
                    result = None
                    result_text = (
                        f"Tool error: {type(tool_exc).__name__}: {tool_exc}. "
                        "This tool call failed; do not repeat the same invalid "
                        "arguments. Inspect the repository root and retry with "
                        "an existing path."
                    )

                chat.messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": result_text,
                })
                tool_observations.append(f"{function['name']}: {result_text}")

                if function["name"] == "get_patch":
                    if (
                        result is not None
                        and not getattr(result, "is_error", False)
                        and result_text
                        and not result_text.startswith("git diff failed")
                    ):
                        self.solution = result_text
                        self.completed = True
                    else:
                        self.error = result_text or "get_patch returned an empty patch"
                    return True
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
            patch_text = await _mcp_result_text(patch_result)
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
    BENCHMARK = "MBPP"
    ITERATION_LIMIT_ERROR = "Maximum MBPP iterations reached without submitting a solution"

    def __init__(self, question: MBPPTaskInput):
        transport = StdioTransport(
            command=sys.executable,
            args=[str(PROJECT_ROOT / "mcp_tools_mbpp.py")],
            cwd=str(PROJECT_ROOT),
        )
        super().__init__(question, transport, str(question.task_id))

    def getChat(self, provider: Provider) -> ChatApiMbpp:
        return ChatApiMbpp(self.question, provider)

    async def tryGeneration(
        self,
        chat: ChatApiMbpp,
        client: Any,
        iteration: int,
        remaining: float,
        request_started: float,
    ) -> bool:
        try:
            generated = chat.generateSandboxCode(timeout=remaining)
        except (NoneMessageError, NoCodeBlockFound) as exc:
            self.error = str(exc)
            chat.addLogDefaultError(self.error)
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
                "test_imports": self.question.test_imports,
            },
        )
        tool_result = json.loads(sandbox_result.data)
        output = tool_result["output"]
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

        if tool_result["success"]:
            self.error = None
            chat.addLogSucces(output)
        else:
            self.error = output
            chat.addLogSandboxError(output)
        return False


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def run(t: str) -> None:
    brrrbrrrr = chikibrrr()

    if t == "mbpp":
        brrrbrrrr.agent_mbpp()
    else:
        brrrbrrrr.agent_swebench()
