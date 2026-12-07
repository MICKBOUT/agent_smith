from common.api.openai_api import ChatApi
from common.config import (
    SYSTEM_PROMPT_MBPP,
    MAX_INPUT_TOKENS_MBPP,
    MAX_OUTPUT_TOKENS_MBPP,
)
from common.models import MBPPTaskInput
from common.utils import getTest


class ChatApiMbpp(ChatApi):
    SYSTEM_PROMPT = SYSTEM_PROMPT_MBPP
    MAX_INPUT_TOKENS = MAX_INPUT_TOKENS_MBPP
    MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS_MBPP

    def _set_question(self, question: MBPPTaskInput) -> None:
        super()._set_question(question)
        self.question = question
        self.messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"{self.question.task_definition}\n"
                f"Function Definition: '{self.question.function_definition}'\n"
                f"assert tests: {getTest(self.question)}"
            },
        ]

    def _get_sandbox_input(self, code: str) -> str:
        return "\n".join([*self.question.test_imports, code])
