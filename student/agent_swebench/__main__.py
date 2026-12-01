import argparse
from common.run import AgentCalling
from common.models import UserConfig


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", default="../cache/swebench_task.json")
    parser.add_argument("--output", default="../cache/swebench_solution.json")
    parser.add_argument("--model-name", default="")
    parser.add_argument("--provider-url", default="")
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
