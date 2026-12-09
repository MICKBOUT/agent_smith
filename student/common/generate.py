import os
import sys
import time
import json
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Generic, TypeVar
from abc import ABC, abstractmethod

import fastmcp
from fastmcp.client.transports import StdioTransport

from common.api import ChatApiMbpp, ChatApiSwe
from common.config import (
    GENERATION_TIMEOUT_MBPP, GENERATION_TIMEOUT_SWE,
    MAX_ITERATION_MBPP, MAX_ITERATION_SWE, SYSTEM_PROMPT_MBPP, SYSTEM_PROMPT_SWE
)
from common.models import (
    LLmGenerationOutput,
    StepMetrics,
    NoneMessageError,
    NoCodeBlockFound,
    SolutionOutput,
    MBPPTaskInput,
    SWEBenchTaskInput,
    Provider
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

    async def recover_after_run_error(self, error: Exception) -> bool:
        """Let a benchmark recover artifacts after its tool session fails."""
        del error
        return False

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
        system_prompt = self.SYSTEM_PROMPT
        if chat and chat.messages:
            first_message = chat.messages[0]
            if first_message.get("role") == "system":
                system_prompt = first_message.get("content") or system_prompt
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
            system_prompt=system_prompt,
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
                    print(
                        f"[{self.BENCHMARK} {self.task_id}] "
                        f"Step {iteration}/{self.MAX_ITERATION}: "
                        "waiting for model response...",
                        flush=True,
                    )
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
            try:
                recovered = await self.recover_after_run_error(exc)
            except Exception as recovery_error:
                self.error += (
                    f"; workspace recovery failed: "
                    f"{type(recovery_error).__name__}: {recovery_error}"
                )
            else:
                if recovered:
                    self.error = (
                        f"Recovered a patch from the task workspace after "
                        f"{type(exc).__name__}: {exc}"
                    )

        return self.build_solution(chat, time.monotonic() - start_time)


class GenerateSwe(Generate[SWEBenchTaskInput, ChatApiSwe]):
    MAX_ITERATION = MAX_ITERATION_SWE
    GENERATION_TIMEOUT = GENERATION_TIMEOUT_SWE
    SYSTEM_PROMPT = SYSTEM_PROMPT_SWE
    BENCHMARK = "swebench"
    ITERATION_LIMIT_ERROR = "Maximum SWE-bench iterations reached without retrieving a patch"
    MAX_CONSECUTIVE_GENERATION_ERRORS = 3
    CONTEXT_COMPACTION_THRESHOLD = 12000
    CONTEXT_RECENT_MESSAGES = 2

    def __init__(self, question: SWEBenchTaskInput, testbed_path: Path):
        self.tools: list[dict[str, Any]] = []
        self.testbed_path = testbed_path
        self.consecutive_generation_errors = 0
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
        chat.code_extraction_warning = None
        try:
            generated = chat.generate(timeout=remaining)
        except (NoneMessageError, NoCodeBlockFound) as exc:
            request_time_ms = (time.monotonic() - request_started) * 1000
            return self._record_invalid_generation(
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
                str(exc),
                assistant_content=chat.last_response or None,
            )

        request_time_ms = (time.monotonic() - request_started) * 1000
        sandbox_input = generated.sandbox_input
        llm_output = generated.response
        assistant_content = generated.response
        if generated.tool_calls:
            llm_output = json.dumps(
                {
                    "response": generated.response,
                    "tool_calls": generated.tool_calls,
                },
                ensure_ascii=False,
            )
            try:
                sandbox_input = chat.tool_calls_to_code(generated.tool_calls)
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                return self._record_invalid_generation(
                    chat,
                    generated,
                    iteration,
                    request_time_ms,
                    f"Could not convert native tool call: {exc}",
                    assistant_content=(
                        "I attempted a native tool call that is not available "
                        "in this sandbox."
                    ),
                    llm_output=llm_output,
                )
            assistant_content = (
                generated.response
                or "I converted the native tool call into this Python code:\n"
                f"```python\n{sandbox_input}\n```"
            )

        if not sandbox_input:
            return self._record_invalid_generation(
                chat,
                generated,
                iteration,
                request_time_ms,
                "The response did not contain executable Python code.",
                assistant_content=assistant_content or None,
                llm_output=llm_output,
            )

        self.consecutive_generation_errors = 0
        result = None
        try:
            result = self._run_sandbox(sandbox_input, remaining)
            sandbox_output = result.stdout or ""
            tool_names = [
                tool["function"]["name"]
                for tool in self.tools
                if isinstance(tool.get("function"), dict)
            ]
            tool_list = "\n".join(tool_names)
            if tool_list:
                tool_list_end = sandbox_output.rfind(tool_list + "\n")
                if tool_list_end >= 0:
                    sandbox_output = sandbox_output[tool_list_end + len(tool_list) + 1:]
            sandbox_stderr = result.stderr or ""
            startup_marker = "Building sandbox image..."
            if startup_marker in sandbox_stderr:
                sandbox_stderr = sandbox_stderr.split(startup_marker, 1)[1]
            if sandbox_stderr:
                sandbox_output += (
                    "\nSandbox stderr:\n" + sandbox_stderr
                    if sandbox_output else sandbox_stderr
                )
            if result.returncode:
                sandbox_output += (
                    f"\nSandbox process exited with status {result.returncode}."
                )
        except subprocess.TimeoutExpired as exc:
            sandbox_output = (
                f"Sandbox execution exceeded the remaining task time "
                f"({remaining:.1f}s): {exc}"
            )
        except OSError as exc:
            sandbox_output = f"Could not start sandbox: {type(exc).__name__}: {exc}"

        if chat.code_extraction_warning:
            sandbox_output = (
                f"Code extraction note: {chat.code_extraction_warning}\n"
                f"{sandbox_output}"
            )

        marker = "final_answer: "
        answer_lines = (
            [
                line[len(marker):]
                for line in result.stdout.splitlines()
                if line.startswith(marker)
            ]
            if result is not None and result.returncode == 0 else []
        )
        if answer_lines:
            try:
                answer = json.loads(answer_lines[-1])
            except json.JSONDecodeError:
                self.error = "Sandbox returned an invalid final_answer payload"
            else:
                if not isinstance(answer, str):
                    self.error = "Sandbox final_answer did not contain a patch string"
                elif answer:
                    if answer.startswith("diff --git "):
                        self.solution = answer
                        self.completed = True
                        self.error = None
                    else:
                        sandbox_output += (
                            "\nRejected final_answer: it did not contain a "
                            "git diff patch. Retrieve a valid patch before "
                            "submitting."
                        )
                else:
                    self.error = "Sandbox final_answer returned an empty patch"

        chat.messages.append({"role": "assistant", "content": assistant_content})
        chat.messages.append({
            "role": "user",
            "content": f"Sandbox observation:\n{sandbox_output}",
        })
        self._compact_conversation(chat)
        self.record_step(
            chat,
            generated,
            iteration,
            request_time_ms,
            sandbox_output,
            llm_output=llm_output,
            sandbox_input=sandbox_input,
        )

        return self.completed or bool(self.error)

    def _compact_conversation(self, chat: ChatApiSwe) -> None:
        """Keep the task and recent tool results while bounding SWE context."""
        if chat._count_request_tokens(chat.messages) <= self.CONTEXT_COMPACTION_THRESHOLD:
            return

        # The system prompt and original task are the first two messages. Keep
        # the latest two assistant/observation pairs verbatim for continuity.
        fixed_messages = chat.messages[:2]
        recent_start = max(2, len(chat.messages) - self.CONTEXT_RECENT_MESSAGES)
        older_messages = chat.messages[2:recent_start]
        recent_messages = chat.messages[recent_start:]

        # Carry forward a bounded rolling note of prior actions and results.
        # Preserve both ends of tool output so errors and final status survive.
        notes = []
        for message in older_messages:
            content = message.get("content") or ""
            if not content:
                continue
            content = " ".join(content.split())
            if len(content) > 500:
                content = content[:250] + " … " + content[-200:]
            notes.append(f"{message.get('role', 'message')}: {content}")
        summary = "\n".join(notes)
        if len(summary) > 2500:
            summary = summary[-2500:]

        compacted = fixed_messages.copy()
        if summary:
            compacted.append({
                "role": "system",
                "content": (
                    "Rolling SWE-bench context summary from earlier turns. "
                    "Use it with the original task and recent observations:\n"
                    + summary
                ),
            })
        compacted.extend(recent_messages)
        chat.messages = compacted

    def _record_invalid_generation(
        self,
        chat: ChatApiSwe,
        generated: LLmGenerationOutput,
        iteration: int,
        request_time_ms: float,
        observation: str,
        *,
        assistant_content: str | None = None,
        llm_output: str | None = None,
    ) -> bool:
        self.consecutive_generation_errors += 1
        observation = (
            f"{observation}\nReturn one complete Python code block and use "
            "the available MCP functions as Python calls."
        )
        if assistant_content:
            chat.messages.append({
                "role": "assistant",
                "content": assistant_content,
            })

        if self.consecutive_generation_errors >= self.MAX_CONSECUTIVE_GENERATION_ERRORS:
            self.error = (
                "Stopped after "
                f"{self.consecutive_generation_errors} consecutive invalid "
                f"model responses. Last error: {observation}"
            )
            observation = self.error

        user_observation = f"Generation error: {observation}"
        if (
            assistant_content is None
            and chat.messages
            and chat.messages[-1].get("role") == "user"
        ):
            chat.messages[-1]["content"] += f"\n\n{user_observation}"
        else:
            chat.messages.append({
                "role": "user",
                "content": user_observation,
            })
        self.record_step(
            chat,
            generated,
            iteration,
            request_time_ms,
            observation,
            llm_output=llm_output,
            sandbox_input="",
        )
        return bool(self.error)

    def _run_sandbox(
        self,
        code: str,
        remaining: float,
    ) -> subprocess.CompletedProcess[str]:
        config_path = PROJECT_ROOT / "student" / "sandbox_config.example.json"
        sandbox_config = json.loads(config_path.read_text(encoding="utf-8"))
        sandbox_config["max_execution_time_seconds"] = max(1, int(remaining))
        sandbox_env = {
            **os.environ,
            "PYTHONUNBUFFERED": "1",
            "TESTBED_PATH": str(self.testbed_path),
            "SWEBENCH_IMAGE": self.question.docker_image,
            "SWEBENCH_EVAL_SCRIPT": self.question.eval_script,
        }

        with tempfile.TemporaryDirectory(prefix="swe-sandbox-") as temp_dir:
            task_config = Path(temp_dir) / "sandbox.json"
            task_config.write_text(
                json.dumps(sandbox_config),
                encoding="utf-8",
            )
            return subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "from sandbox.sandbox import main; main()",
                    "--mcp-stdio",
                    shlex.join([
                        "python",
                        str(PROJECT_ROOT / "mcp_tools_swebench.py"),
                    ]),
                    str(task_config),
                ],
                input=code,
                capture_output=True,
                text=True,
                cwd=PROJECT_ROOT,
                env=sandbox_env,
                timeout=max(1, remaining) + 5,
                check=False,
            )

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
            elif not self.error:
                self.error = patch_text or "No repository changes were produced"
        except Exception as exc:
            if not self.error:
                self.error = (
                    f"Could not retrieve final patch: {type(exc).__name__}: {exc}"
                )

    async def recover_after_run_error(self, error: Exception) -> bool:
        """Recover repository edits if the MCP transport closes unexpectedly."""
        del error
        result = subprocess.run(
            ["git", "-c", "core.fileMode=false", "--no-pager", "diff", "HEAD", "--"],
            cwd=self.testbed_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode or not result.stdout:
            return False
        self.solution = result.stdout
        return True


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
            if isinstance(exc, NoneMessageError):
                self.error = (
                    "The model returned no content. Return one non-empty "
                    "Python code block containing the requested function. "
                    f"Response details: {exc}"
                )
            else:
                self.error = (
                    "The response did not contain a non-empty Python code "
                    "block. Return one complete Python code block containing "
                    "the requested function."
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
