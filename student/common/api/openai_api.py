from typing import Any, cast, Optional
from abc import ABC, abstractmethod
import json
import re

import tiktoken
import openai

from common.config import (
    LOGTAG,
    DEFAULT_TEMPERATURE,
    DEFAULT_REQUEST_TIMEOUT,
    SYSTEM_SUCCES_MESSAGE,
    SYSTEM_ERROR_MESSAGE,
)
from common.models import NoCodeBlockFound, NoneMessageError, LLmGenerationOutput
from common.utils import getAPIkeys
from common.config import Provider


class ChatApi(ABC):
    MAX_INPUT_TOKENS = 10000
    MAX_OUTPUT_TOKENS = 10000
    MAX_OUTPUT_TOKENS_PER_REQUEST = 1024
    MAX_REASONING_TOKENS_PER_REQUEST = 128
    # Leave headroom for providers that report slightly more tokens than requested.
    OUTPUT_TOKEN_SAFETY_MARGIN = 32
    llm_provider: Provider
    messages: list[dict[str, Any]]

    def __init__(
        self,
        question: Any,
        llm_provider: Provider,
        tools: Optional[list[dict[str, Any]]] = None,
    ):
        self.llm_provider = llm_provider
        self._set_question(question)
        self.tools = tools
        self.api_keys = getAPIkeys(llm_provider)
        self.api_key_index = 0
        self.total_requests = 0
        self.last_response = ""
        self.last_input_tokens = 0
        self.last_output_tokens = 0
        self.last_retries = 0
        self.last_response_reasoning_only = False

    @abstractmethod
    def _set_question(self, question: Any) -> None:
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.messages = []

    @abstractmethod
    def _get_sandbox_input(self, code: str) -> str:
        return code

    def _get_client(
        self,
        timeout: float = DEFAULT_REQUEST_TIMEOUT,
        api_key: Optional[str] = None,
    ) -> openai.OpenAI:
        return openai.OpenAI(
            base_url=self.llm_provider.URL,
            api_key=api_key or self.api_keys[self.api_key_index],
            max_retries=0,
            timeout=timeout
        )

    def _count_message_tokens(self, messages: list[dict[str, str]]) -> int:
        try:
            encoding = tiktoken.encoding_for_model(
                self.llm_provider.MODEL_NAME
            )
        except KeyError:
            encoding = tiktoken.get_encoding("cl100k_base")

        token_count = 2
        for message in messages:
            token_count += 4
            token_count += len(encoding.encode(message["role"]))
            token_count += len(encoding.encode(message.get("content") or ""))
            if message.get("tool_calls"):
                token_count += len(encoding.encode(json.dumps(message["tool_calls"])))
        return token_count

    def _count_request_tokens(self, messages: list[dict[str, Any]]) -> int:
        count = self._count_message_tokens(messages)
        if self.tools:
            try:
                encoding = tiktoken.encoding_for_model(self.llm_provider.MODEL_NAME)
            except KeyError:
                encoding = tiktoken.get_encoding("cl100k_base")
            count += len(encoding.encode(json.dumps(self.tools, ensure_ascii=False)))
        return count

    def _get_request_messages(self) -> list[dict[str, Any]]:
        remaining_input = self.MAX_INPUT_TOKENS - self.total_input_tokens
        if self._count_request_tokens(self.messages) > remaining_input:
            raise ValueError("Cumulative input token limit reached")
        return self.messages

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
            raise NoCodeBlockFound("No non-empty Python code block was found")
        return "\n\n".join(code_blocks)

    def _generate_once(
        self,
        client: openai.OpenAI,
        *,
        disable_reasoning: bool = False,
    ) -> LLmGenerationOutput:
        try:
            self.last_response_reasoning_only = False
            remaining_output = self.MAX_OUTPUT_TOKENS - self.total_output_tokens
            if remaining_output <= self.OUTPUT_TOKEN_SAFETY_MARGIN:
                raise ValueError("Cumulative output token limit reached")
            request_messages = self._get_request_messages()
            max_request_tokens = min(
                remaining_output - self.OUTPUT_TOKEN_SAFETY_MARGIN,
                self.MAX_OUTPUT_TOKENS_PER_REQUEST - self.OUTPUT_TOKEN_SAFETY_MARGIN,
            )
            request: dict[str, Any] = dict(
                model=self.llm_provider.MODEL_NAME,
                messages=cast(list[openai.types.chat.ChatCompletionMessageParam], request_messages),
                stop=["<end_code>"],
                max_tokens=max_request_tokens,
                temperature=DEFAULT_TEMPERATURE,
            )
            if self.tools:
                request["tools"] = self.tools
            reasoning = (
                {"effort": "none"}
                if disable_reasoning
                else {
                    "max_tokens": min(
                        self.MAX_REASONING_TOKENS_PER_REQUEST,
                        max(1, max_request_tokens // 2),
                    )
                }
            )
            request["extra_body"] = {"reasoning": reasoning}
            self.total_requests += 1
            try:
                response = client.chat.completions.create(**request)
            except openai.BadRequestError as exc:
                reasoning_error_body = json.dumps(
                    getattr(exc, "body", None),
                    default=str,
                )
                if "reasoning" not in f"{exc} {reasoning_error_body}".lower():
                    raise
                request.pop("extra_body")
                self.total_requests += 1
                response = client.chat.completions.create(**request)

            usage = getattr(response, "usage", None)
            input_tokens, output_tokens = 0, 0
            if usage is not None:
                input_tokens = usage.prompt_tokens or 0
                output_tokens = usage.completion_tokens or 0
            self.total_input_tokens += input_tokens
            self.total_output_tokens += output_tokens
            self.last_input_tokens += input_tokens
            self.last_output_tokens += output_tokens

            choices = getattr(response, "choices", None)
            if not choices:
                raise NoneMessageError("The model returned no response choices")

            choice = choices[0]
            message_obj = choice.message
            message = message_obj.content
            tool_calls = [call.model_dump() for call in (message_obj.tool_calls or [])]
            if isinstance(message, str):
                response_text = message
            elif isinstance(message, list):
                text_parts = []
                for part in message:
                    text: Any = (
                        part.get("text")
                        if isinstance(part, dict)
                        else getattr(part, "text", None)
                    )
                    if isinstance(text, str):
                        text_parts.append(text)
                response_text = "".join(text_parts)
            else:
                response_text = ""
            self.last_response = response_text
            usage_details = getattr(usage, "completion_tokens_details", None)
            reasoning_tokens = getattr(usage_details, "reasoning_tokens", None)
            refusal = bool(getattr(message_obj, "refusal", None))
            self.last_response_reasoning_only = (
                not response_text.strip()
                and not tool_calls
                and bool(reasoning_tokens)
                and not refusal
            )
            if not response_text.strip() and not tool_calls:
                if self.last_response_reasoning_only and not disable_reasoning:
                    print(
                        f"{LOGTAG} Reasoning-only response; retrying once "
                        "with reasoning disabled",
                        flush=True,
                    )
                    self.last_retries += 1
                    retry = self._generate_once(client, disable_reasoning=True)
                    retry.input_tokens += input_tokens
                    retry.output_tokens += output_tokens
                    return retry
                raise NoneMessageError(
                    "The model returned no visible content "
                    f"(finish_reason={getattr(choice, 'finish_reason', None)}, "
                    f"completion_tokens={output_tokens}, "
                    f"reasoning_tokens={reasoning_tokens}, refusal={refusal})"
                )
            code = self.extract_code(response_text) if not tool_calls else ""
            return LLmGenerationOutput(
                response=response_text,
                code=code,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                sandbox_input=self._get_sandbox_input(code),
                tool_calls=tool_calls,
            )

        except openai.APIStatusError as e:
            detail: Any = getattr(e, "body", None)
            if detail is None:
                detail = getattr(getattr(e, "response", None), "text", None)
            print(
                LOGTAG,
                f"{type(e).__name__} (HTTP {e.status_code}): {e}",
                flush=True,
            )
            print(
                f"{LOGTAG} Request target: model={self.llm_provider.MODEL_NAME}, "
                f"base_url={self.llm_provider.URL}",
                flush=True,
            )
            if detail:
                print(f"{LOGTAG} API response body: {detail}", flush=True)
            if getattr(e, "request_id", None):
                print(f"{LOGTAG} API request ID: {e.request_id}", flush=True)
            raise
        except (
            openai.APITimeoutError,
            NoneMessageError,
            openai.RateLimitError,
            openai.InternalServerError,
            NoCodeBlockFound
        ) as e:
            print(LOGTAG, type(e).__name__, flush=True)
            raise

    def add_log_sandbox_error(self, message: str) -> None:
        self.messages.append({"role": "system", "content": message})
        self.messages.append({"role": "user", "content": SYSTEM_ERROR_MESSAGE})

    def add_log_default_error(self, message: str) -> None:
        self.messages.append({"role": "system", "content": message})

    def add_log_success(self, message: Optional[str] = None) -> None:
        self.messages.append({
            "role": "user",
            "content": f"Sandbox observation: {message}\n{SYSTEM_SUCCES_MESSAGE}",
        })

    def generate(self, timeout: float = DEFAULT_REQUEST_TIMEOUT) -> LLmGenerationOutput:
        request_timeout = min(timeout, DEFAULT_REQUEST_TIMEOUT)
        starting_key_index = self.api_key_index
        for attempt in range(len(self.api_keys)):
            self.last_retries = attempt
            self.last_response = ""
            self.last_input_tokens = self.last_output_tokens = 0
            key_index = (starting_key_index + attempt) % len(self.api_keys)
            try:
                with self._get_client(request_timeout, self.api_keys[key_index]) as client:
                    generated = self._generate_once(client)
                    generated.retries = self.last_retries
                    return generated
            except (openai.RateLimitError, openai.InternalServerError) as exc:
                if attempt + 1 == len(self.api_keys):
                    raise
                self.api_key_index = (key_index + 1) % len(self.api_keys)
                reason = (
                    "Rate limit reached"
                    if isinstance(exc, openai.RateLimitError)
                    else f"{type(exc).__name__} (HTTP {exc.status_code})"
                )
                print(
                    f"{LOGTAG} {reason}; switching API key "
                    f"({attempt + 1}/{len(self.api_keys) - 1})",
                    flush=True,
                )
        raise RuntimeError("No API keys are configured")
