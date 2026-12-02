import asyncio
import json
from typing import Optional

from common.generate import GenerateMbpp, GenerateSwe

from common.config import UserProvider, Provider, ERRORTAG
from common.models import SolutionOutput
from common.utils import check_apikeys_available, load_mbpp_question, load_swe_question, getAPIkey
from sandbox.swebench_repo import load_swebench_repository


def _write_solution(solution: SolutionOutput, output: str) -> None:
    try:
        with open(output, "w", encoding="utf-8") as output_file:
            json.dump(solution.model_dump(), output_file, indent=2)
    except (OSError, TypeError, ValueError) as exc:
        print(f"Error writing solution to '{output}': {exc}")


class AgentCalling:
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
        task_file: str,
        output: str,
        model_name: str,
        provider_url: str,
    ) -> None:
        """Run MBPP"""
        self._addUserModel(model_name, provider_url)
        try:
            question = load_mbpp_question(task_file)
        except OSError as e:
            print(f"{ERRORTAG} Could not open/read file: {e}")
            return

        solution = asyncio.run(GenerateMbpp(question).run(self.provider_lst))
        _write_solution(solution, output)

    def agent_swebench(
        self,
        task_file: str,
        output: str,
        model_name: str,
        provider_url: str,
    ) -> None:
        self._addUserModel(model_name, provider_url)
        try:
            question = load_swe_question(task_file)
        except OSError as e:
            print(f"{ERRORTAG} Could not open/read file: {e}")
            return

        with load_swebench_repository(question.docker_image) as testbed_path:
            solution = asyncio.run(
                GenerateSwe(question, testbed_path).run(self.provider_lst)
            )
        _write_solution(solution, output or "output.json")


def run(t: str) -> None:
    calling = AgentCalling()

    if t == "mbpp":
        calling.agent_mbpp()
    else:
        calling.agent_swebench()
