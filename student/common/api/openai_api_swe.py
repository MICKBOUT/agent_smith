from common.api.openai_api import ChatApi
from common.config import (
    SYSTEM_PROMPT_SWE,
    MAX_INPUT_TOKENS_SWE,
    MAX_OUTPUT_TOKENS_SWE,
)
from common.models import SWEBenchTaskInput


class ChatApiSwe(ChatApi):
    SYSTEM_PROMPT = SYSTEM_PROMPT_SWE
    MAX_INPUT_TOKENS = MAX_INPUT_TOKENS_SWE
    MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS_SWE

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
        """SWE-bench uses native API tool calls, not sandboxed Python snippets."""
        return ""

    def _get_sandbox_input(self, code: str) -> str:
        return code
