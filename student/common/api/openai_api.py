from typing import Any, cast, Optional
from abc import ABC, abstractmethod
import json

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
    INTERNAL_SERVER_ERROR_RETRIES = 3
    llm_provider: Provider
    messages: list[dict[str, Any]]

    def __init__(self, question: Any, llm_provider: Provider, tools: list[dict[str, Any]] = None):
        self.llm_provider = llm_provider
        self._setQuestion(question)
        self._setTools(tools)
        self.interrnal_retry = 0
        self.api_keys = getAPIkeys(llm_provider)
        self.api_key_index = 0

    def _setTools(self, tools: Optional[list[dict[str, Any]]]) -> None:
        self.tools = tools

    @abstractmethod
    def _setQuestion(self) -> None:
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.messages = []

    @abstractmethod
    def _getSandboxIntput(self, code: str) -> str:
        return code

    def _getClient(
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

    def printModelslst(self, client: openai.OpenAI) -> None:
        models = [m.id for m in client.models.list()]
        for model in models:
            print(model)

    def _countMessageTokens(self, messages: list[dict[str, str]]) -> int:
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

    def _countRequestTokens(self, messages: list[dict[str, Any]]) -> int:
        count = self._countMessageTokens(messages)
        if self.tools:
            try:
                encoding = tiktoken.encoding_for_model(self.llm_provider.MODEL_NAME)
            except KeyError:
                encoding = tiktoken.get_encoding("cl100k_base")
            count += len(encoding.encode(json.dumps(self.tools, ensure_ascii=False)))
        return count

    def _getRequestMessages(self) -> list[dict[str, Any]]:
        remaining_input = self.MAX_INPUT_TOKENS - self.total_input_tokens
        if remaining_input <= 0:
            raise ValueError("Cumulative input token limit reached")
        base_messages = self.messages[:2]
        if self._countRequestTokens(base_messages) > remaining_input:
            raise ValueError("The system prompt and task exceed the remaining cumulative input token budget")

        # Keep an assistant tool call and its matching tool results together.
        history = self.messages[2:]
        groups: list[list[dict[str, Any]]] = []
        index = 0
        while index < len(history):
            message = history[index]
            group = [message]
            if message.get("tool_calls"):
                pending_ids = {
                    call.get("id") for call in message["tool_calls"]
                }
                cursor = index + 1
                while cursor < len(history) and history[cursor].get("role") == "tool":
                    if history[cursor].get("tool_call_id") in pending_ids:
                        group.append(history[cursor])
                    cursor += 1
                    if not pending_ids.difference(
                        item.get("tool_call_id") for item in group[1:]
                    ):
                        break
                index = cursor
            else:
                index += 1
            groups.append(group)

        recent_messages: list[dict[str, Any]] = []
        for group in reversed(groups):
            candidate = base_messages + group + recent_messages
            if self._countRequestTokens(candidate) > remaining_input:
                break
            recent_messages = group + recent_messages

        return base_messages + recent_messages

    @staticmethod
    def extractCode(message: str) -> str:
        start = message.find("```python")
        if start < 0:
            raise NoCodeBlockFound("no ```python block")
        start += len("```python")
        end = message.find("```", start)
        if end < 0:
            end = len(message)  # todo: this is ugly asf
        #     raise NoCodeBlockFound("unclosed code block")
        return message[start:end].strip()

    def _genCode(self, client: openai.OpenAI) -> LLmGenerationOutput:
        try:
            request_messages = self._getRequestMessages()
            remaining_output = (self.MAX_OUTPUT_TOKENS - self.total_output_tokens) // 2
            if remaining_output <= 0:
                raise ValueError("Cumulative output token limit reached")
            request = dict(
                model=self.llm_provider.MODEL_NAME,
                messages=cast(list[openai.types.chat.ChatCompletionMessageParam], request_messages),
                stop=["<end_code>"],
                max_tokens=remaining_output,
                temperature=DEFAULT_TEMPERATURE,
            )
            if self.tools:
                request["tools"] = self.tools
            response = client.chat.completions.create(**request)

            choices = getattr(response, "choices", None)
            if not choices:
                raise NoneMessageError("The model returned no response choices")

            message_obj = choices[0].message
            message = message_obj.content
            tool_calls = [call.model_dump() for call in (message_obj.tool_calls or [])]

            if not isinstance(message, str) and not tool_calls:
                raise NoneMessageError

            usage = getattr(response, "usage", None)
            input_tokens, output_tokens = 0, 0
            if usage is not None:
                input_tokens, output_tokens = usage.prompt_tokens or 0, usage.completion_tokens or 0
            self.total_input_tokens += input_tokens
            self.total_output_tokens += output_tokens
            response_text = message or ""
            code = self.extractCode(response_text) if not tool_calls else ""
            return LLmGenerationOutput(
                response=response_text,
                code=code,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                sandbox_input=self._getSandboxIntput(code),
                tool_calls=tool_calls,
            )

        except openai.InternalServerError as e:
            self.interrnal_retry += 1
            if self.interrnal_retry > self.INTERNAL_SERVER_ERROR_RETRIES:
                raise
            else:
                print(f"{LOGTAG} {type(e).__name__} RETRY {self.interrnal_retry}/{self.INTERNAL_SERVER_ERROR_RETRIES}", flush=True)
                return self._genCode(client)

        except openai.RateLimitError:
            raise
        except openai.APIStatusError as e:
            detail = getattr(e, "body", None)
            if detail is None:
                detail = getattr(getattr(e, "response", None), "text", None)
            print(
                LOGTAG,
                self.llm_provider.NAME,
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
        except openai.APITimeoutError as e:
            print(LOGTAG, type(e).__name__, flush=True)
            raise
        except NoneMessageError:
            print(LOGTAG, "None Message RETRY", flush=True)
            raise
        except NoCodeBlockFound:
            print(LOGTAG, "No CodeBlock Found\n", flush=True)
            print(message if "message" in locals() else "", flush=True)
            raise
        return ""

    def addLogSandboxError(self, message: str) -> None:
        self.messages.append({"role": "system", "content": message})
        self.messages.append({"role": "user", "content": SYSTEM_ERROR_MESSAGE})

    def addLogDefaultError(self, message: str) -> None:
        self.messages.append({"role": "system", "content": message})

    def addLogSucces(self, message: Optional[str] = None) -> None:
        self.messages.append({
            "role": "user",
            "content": f"Sandbox observation: {message}\n{SYSTEM_SUCCES_MESSAGE}",
        })

    def generateSandboxCode(self, timeout: float = DEFAULT_REQUEST_TIMEOUT) -> LLmGenerationOutput:
        request_timeout = min(timeout, DEFAULT_REQUEST_TIMEOUT)
        starting_key_index = self.api_key_index
        for attempt in range(len(self.api_keys)):
            key_index = (starting_key_index + attempt) % len(self.api_keys)
            try:
                with self._getClient(request_timeout, self.api_keys[key_index]) as client:
                    return self._genCode(client)
            except openai.RateLimitError:
                if attempt + 1 == len(self.api_keys):
                    raise
                self.api_key_index = (key_index + 1) % len(self.api_keys)
                print(
                    f"{LOGTAG} Rate limit reached; switching API key "
                    f"({attempt + 1}/{len(self.api_keys) - 1})",
                    flush=True,
                )
        raise RuntimeError("No API keys are configured")
