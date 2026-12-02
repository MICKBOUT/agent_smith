import asyncio
import json
from common.generate import GenerateMbpp, GenerateSwe

from common.config import UserProvider, Provider, ERRORTAG
from common.models import SolutionOutput
from common.utils import load_mbpp_question, load_swe_question, getAPIkey
from sandbox.swebench_repo import load_swebench_repository


def _write_solution(solution: SolutionOutput, output: str) -> None:
    try:
        with open(output, "w", encoding="utf-8") as output_file:
            json.dump(solution.model_dump(), output_file, indent=2)
    except (OSError, TypeError, ValueError) as exc:
        print(f"Error writing solution to '{output}': {exc}")


class AgentCalling:
    @staticmethod
    def check_user_apikey(provider_url: str, model_name: str) -> Provider:
        provider = UserProvider(provider_url, model_name)
        try:
            getAPIkey(provider)
        except ValueError as exc:
            raise ValueError(
                f"No API key found for {provider_url}. Set the generic API_KEY variable."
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
        provider = self._getUserModel(model_name, provider_url)
        try:
            question = load_mbpp_question(task_file)
        except OSError as e:
            print(f"{ERRORTAG} Could not open/read file: {e}")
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
        provider = self._getUserModel(model_name, provider_url)
        try:
            question = load_swe_question(task_file)
        except OSError as e:
            print(f"{ERRORTAG} Could not open/read file: {e}")
            return

        with load_swebench_repository(question.docker_image) as testbed_path:
            solution = asyncio.run(
                GenerateSwe(question, testbed_path).run(provider)
            )
        _write_solution(solution, output or "output.json")
