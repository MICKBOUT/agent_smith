import argparse
from common import AgentCalling
from common.models import UserConfig


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", default="../cache/swebench_task.json")
    parser.add_argument("--output", default="../cache/swebench_solution.json")
    parser.add_argument("--model-name", required=True, help="Model identifier to use")
    parser.add_argument("--provider-url", required=True, help="OpenAI-compatible provider API base URL")
    args = parser.parse_args()
    config = UserConfig(
        task_file=args.task_file,
        output=args.output,
        model_name=args.model_name,
        provider_url=args.provider_url,
    )

    calling = AgentCalling()
    calling.agent_swebench(**config.model_dump())


if __name__ == "__main__":
    main()
