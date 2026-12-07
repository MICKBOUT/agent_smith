import asyncio
import json
from pathlib import Path
from common.generate import GenerateMbpp, GenerateSwe

from common.config import UserProvider, Provider, ERRORTAG
from common.models import SolutionOutput
from common.utils import load_mbpp_question, load_swe_question, getAPIkey
from sandbox.swebench_repo import load_swebench_repository


def _write_solution(solution: SolutionOutput, output: str) -> None:
    try:
        output = output or "output.json"
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        with open(output, "w", encoding="utf-8") as output_file:
            json.dump(solution.model_dump(), output_file, indent=2)
    except (OSError, TypeError, ValueError) as exc:
        print(f"{ERRORTAG} writing solution to '{output}': {exc}")


def _failed_solution(task_id: str, benchmark: str, error: Exception) -> SolutionOutput:
    return SolutionOutput(
        task_id=task_id,
        benchmark=benchmark,
        success=False,
        solution="",
        iterations=0,
        total_requests=0,
        total_input_tokens=0,
        total_output_tokens=0,
        total_time_seconds=0,
        error=f"{type(error).__name__}: {error}",
    )


class AgentCalling:
    @staticmethod
    def check_user_apikey(provider_url: str, model_name: str) -> Provider:
        provider = UserProvider(provider_url, model_name)
        try:
            getAPIkey(provider)
        except ValueError as exc:
            raise ValueError(
                f"No API key found for {provider_url}. Set API_KEYS or API_KEY."
            ) from exc
        return provider

    def _getUserModel(self, model_name: str, provider_url: str) -> Provider:
        return self.check_user_apikey(provider_url, model_name)

    def agent_mbpp(
        self,
        task_file: str,
        output: str,
        model_name: str,
        provider_url: str,
    ) -> None:
        """Run MBPP"""
        try:
            question = load_mbpp_question(task_file)
        except (OSError, ValueError) as e:
            print(f"{ERRORTAG} Could not open/read file: {e}")
            return

        try:
            provider = self._getUserModel(model_name, provider_url)
        except ValueError as exc:
            print(f"{ERRORTAG} {exc}")
            _write_solution(_failed_solution(str(question.task_id), "mbpp", exc), output)
            return

        solution = asyncio.run(GenerateMbpp(question).run(provider))
        _write_solution(solution, output)

    def agent_swebench(
        self,
        task_file: str,
        output: str,
        model_name: str,
        provider_url: str,
    ) -> None:
        try:
            question = load_swe_question(task_file)
        except (OSError, ValueError) as e:
            print(f"{ERRORTAG} Could not open/read file: {e}")
            return

        try:
            provider = self._getUserModel(model_name, provider_url)
            with load_swebench_repository(question.docker_image) as testbed_path:
                solution = asyncio.run(
                    GenerateSwe(question, testbed_path).run(provider)
                )
        except Exception as exc:
            print(f"{ERRORTAG} {exc}")
            solution = _failed_solution(question.instance_id, "swebench", exc)
        _write_solution(solution, output)
