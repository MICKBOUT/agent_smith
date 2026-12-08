import json
import re
from typing import Any

from common.api.openai_api import ChatApi
from common.config import (
    Provider,
    SYSTEM_PROMPT_SWE,
    MAX_INPUT_TOKENS_SWE,
    MAX_OUTPUT_TOKENS_SWE,
)
from common.models import NoCodeBlockFound, SWEBenchTaskInput


class ChatApiSwe(ChatApi):
    SYSTEM_PROMPT = SYSTEM_PROMPT_SWE
    MAX_INPUT_TOKENS = MAX_INPUT_TOKENS_SWE
    MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS_SWE

    def __init__(
        self,
        question: SWEBenchTaskInput,
        llm_provider: Provider,
        tools: list[dict[str, Any]] | None = None,
    ):
        self.code_extraction_warning: str | None = None
        super().__init__(question, llm_provider)
        self.available_tools = tools or []
        self.available_tool_names = {
            tool["function"]["name"]
            for tool in self.available_tools
            if isinstance(tool.get("function"), dict)
            and isinstance(tool["function"].get("name"), str)
        }
        if self.available_tools:
            manual = "\n".join(
                f"- {tool['function']['name']}: "
                f"{tool['function'].get('description', '')}\n"
                f"  Parameters: "
                f"{json.dumps(tool['function'].get('parameters', {}), ensure_ascii=False)}"
                for tool in self.available_tools
            )
            self.messages[0]["content"] += (
                "\n\n## Connected MCP tool manual\n" + manual
            )

    def _set_question(self, question: SWEBenchTaskInput) -> None:
        super()._set_question(question)
        self.question = question
        self.messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"hints text: {self.question.hints_text}\n"
                f"problem statement: {self.question.problem_statement}\n"
                f"repository: {self.question.repo}\n"
                f"evaluation script: {self.question.eval_script}\n"
                "Use run_command with the repository root as workdir to run tests and the evaluation script.\n"
            },
        ]

    @staticmethod
    def extract_code(message: str) -> str:
        blocks = re.findall(
            r"```python\s*(.*?)(?:```|\Z)",
            message,
            re.DOTALL | re.IGNORECASE,
        )
        code_blocks = [
            re.sub(
                r"\s*(?:<end_code>|end_code)\s*\Z",
                "",
                block,
                flags=re.IGNORECASE,
            ).strip()
            for block in blocks
        ]
        code_blocks = [block for block in code_blocks if block]
        if not code_blocks:
            raise NoCodeBlockFound("No Python code block was found")
        return "\n\n".join(code_blocks)

    def _get_sandbox_input(self, code: str) -> str:
        openings = len(re.findall(
            r"```python\s*",
            self.last_response,
            re.IGNORECASE,
        ))
        closed_blocks = len(re.findall(
            r"```python\s*.*?```",
            self.last_response,
            re.DOTALL | re.IGNORECASE,
        ))
        warnings = []
        if openings > 1:
            warnings.append(
                f"Combined {openings} Python blocks and executed them in order."
            )
        if openings > closed_blocks:
            warnings.append(
                "The final Python fence was unclosed; treated the remaining "
                "response as code."
            )
        self.code_extraction_warning = " ".join(warnings) or None
        return code

    def tool_calls_to_code(self, tool_calls: list[dict[str, Any]]) -> str:
        """Convert unexpected native function calls into sandbox Python calls."""
        lines = []
        for call in tool_calls:
            function = call.get("function")
            if not isinstance(function, dict):
                raise ValueError("Invalid native tool call")
            name = function.get("name")
            if (
                not isinstance(name, str)
                or not name.isidentifier()
                or name not in self.available_tool_names
            ):
                raise ValueError(f"Unknown MCP tool in native call: {name!r}")

            arguments = function.get("arguments", {})
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            if not isinstance(arguments, dict):
                raise ValueError(f"Arguments for {name} must be an object")
            lines.append(f"print({name}(**{arguments!r}))")
        return "\n".join(lines)
