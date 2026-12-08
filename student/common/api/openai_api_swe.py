import html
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

    def extract_code(self, message: str) -> str:
        """Accept fenced Python or provider text-form MCP calls."""
        try:
            return super().extract_code(message)
        except NoCodeBlockFound:
            for parser in (
                self._extract_hermes_tool_calls,
                self._extract_react_tool_calls,
                self._extract_invoke_tool_calls,
            ):
                calls = parser(message)
                if calls:
                    return self.tool_calls_to_code(calls)
            raise

    @staticmethod
    def _call(name: str, arguments: Any) -> dict[str, Any]:
        return {"function": {"name": name, "arguments": arguments}}

    def _extract_hermes_tool_calls(self, message: str) -> list[dict[str, Any]]:
        """Parse JSON/Hermes ``<tool_call>{...}</tool_call>`` blocks."""
        calls = []
        for match in re.finditer(
            r"<tool_call>\s*([\s\S]*?)\s*</tool_call>",
            message,
            re.IGNORECASE,
        ):
            try:
                payload = json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and isinstance(payload.get("name"), str):
                calls.append(self._call(payload["name"], payload.get("arguments", {})))
        return calls

    def _extract_react_tool_calls(self, message: str) -> list[dict[str, Any]]:
        """Parse ReAct ``Action`` / ``Action Input`` tool-call blocks."""
        pattern = re.compile(
            r"(?im)^\s*Action\s*:\s*([A-Za-z_][\w.]*)\s*\n"
            r"\s*Action Input\s*:\s*([\s\S]*?)"
            r"(?=^\s*(?:Action|Observation)\s*:|\Z)"
        )
        calls = []
        for match in pattern.finditer(message):
            payload = match.group(2).strip()
            try:
                arguments = json.loads(payload)
            except json.JSONDecodeError:
                arguments = payload
            calls.append(self._call(match.group(1), arguments))
        return calls

    def _extract_invoke_tool_calls(self, message: str) -> list[dict[str, Any]]:
        """Parse Anthropic-style ``<invoke name=...>`` blocks."""
        calls = []
        for match in re.finditer(
            r"<invoke\b([^>]*)>([\s\S]*?)</invoke\s*>",
            message,
            re.IGNORECASE,
        ):
            name_match = re.search(
                r"\bname\s*=\s*(['\"])(.*?)\1", match.group(1)
            )
            if not name_match:
                continue
            arguments = {
                parameter.group(2): html.unescape(parameter.group(3).strip())
                for parameter in re.finditer(
                    r"<parameter\b[^>]*\bname\s*=\s*(['\"])(.*?)\1[^>]*>"
                    r"([\s\S]*?)</parameter\s*>",
                    match.group(2),
                    re.IGNORECASE,
                )
            }
            calls.append(self._call(name_match.group(2), arguments))
        return calls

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
        """Convert provider tool calls into whitelisted sandbox Python calls."""
        lines = []
        for call in tool_calls:
            function = call.get("function")
            if not isinstance(function, dict):
                raise ValueError("Invalid native tool call")
            name = function.get("name")
            arguments = function.get("arguments", {})
            if isinstance(arguments, str):
                raw_arguments = re.sub(
                    r"\s*(?:<end_code>|end_code)\s*\Z", "", arguments
                ).strip()
                if name in {"code", "python", "run_python"}:
                    try:
                        source: Any = json.loads(raw_arguments)
                    except json.JSONDecodeError:
                        source = raw_arguments
                    if isinstance(source, dict):
                        source = next((
                            source[key]
                            for key in ("code", "source", "python", "content")
                            if isinstance(source.get(key), str)
                        ), "")
                    if not isinstance(source, str) or not source.strip():
                        raise ValueError("Native code call did not contain Python source")
                    code_match = re.search(
                        r"```(?:python)?\s*([\s\S]*?)```", source,
                        re.IGNORECASE,
                    )
                    source = code_match.group(1).strip() if code_match else source.strip()
                    lines.append(self._get_sandbox_input(source))
                    continue
                arguments = json.loads(raw_arguments)
            elif name in {"code", "python", "run_python"}:
                source = next((
                    arguments[key]
                    for key in ("code", "source", "python", "content")
                    if isinstance(arguments, dict) and isinstance(arguments.get(key), str)
                ), "")
                if not source.strip():
                    raise ValueError("Native code call did not contain Python source")
                lines.append(self._get_sandbox_input(source))
                continue

            if not isinstance(name, str):
                raise ValueError("Native tool call did not include a tool name")
            if name not in self.available_tool_names:
                alias = name.rsplit(".", 1)[-1]
                if alias not in self.available_tool_names:
                    raise ValueError(f"Unknown MCP tool in native call: {name!r}")
                name = alias
                if name == "search_code" and isinstance(arguments, dict):
                    arguments = {
                        "pattern": arguments.get("pattern", arguments.get("query", "")),
                        "file_pattern": (
                            arguments.get("file_pattern")
                            or arguments.get("path")
                            or "**/*.py"
                        ),
                    }
            if not isinstance(arguments, dict):
                raise ValueError(f"Arguments for {name} must be an object")

            tool = next(
                item for item in self.available_tools
                if item.get("function", {}).get("name") == name
            )
            schema = tool["function"].get("parameters", {})
            properties = schema.get("properties", {})
            required = set(schema.get("required", []))
            unknown_arguments = set(arguments) - set(properties)
            if unknown_arguments:
                raise ValueError(
                    f"Unknown arguments for {name}: {sorted(unknown_arguments)}"
                )
            for key, value in list(arguments.items()):
                value_type = properties.get(key, {}).get("type")
                if isinstance(value, str):
                    if value_type == "integer":
                        arguments[key] = int(value)
                    elif value_type == "number":
                        arguments[key] = float(value)
                    elif value_type == "boolean":
                        normalized = value.lower()
                        if normalized not in {"true", "false"}:
                            raise ValueError(f"Invalid boolean argument {key!r}")
                        arguments[key] = normalized == "true"
                    elif value_type in {"array", "object"}:
                        arguments[key] = json.loads(value)
            missing_arguments = required - set(arguments)
            if missing_arguments:
                raise ValueError(
                    f"Missing arguments for {name}: {sorted(missing_arguments)}"
                )
            lines.append(f"print({name}(**{arguments!r}))")
        return "\n".join(lines)
