VENV			= .venv
DEV_DIR			= .dev
MOULINETTE_DIR	= moulinette
FLAKE8_EXCLUDE	= --exclude $(VENV),$(DEV_DIR),$(MOULINETTE_DIR)
MYPY_EXCLUDE	= --exclude '(^|/)(\.venv|\.dev|moulinette)(/|$$)'

SRC		= student
CACHE	= cache
# MODEL_NAME ?= google/gemma-4-31b-it
MODEL_NAME ?= qwen/qwen3.7-flash
PROVIDER_URL ?= "https://openrouter.ai/api/v1"
# MODEL_NAME ?= gemini-3.5-flash-lite
# PROVIDER_URL ?= "https://generativelanguage.googleapis.com/v1beta/openai/"

.PHONY: install get-task-mbpp get-task-swebench get-task-both run-mbpp run-swebench benchmark-swebench moulinette-mbpp moulinette-swe lint lint-strict clean

install:
	cd student && uv sync

get-task-mbpp:
	cd moulinette && env -u VIRTUAL_ENV uv run moulinette_eval dump mbpp --output ../cache/mbpp_task.json

get-task-swebench:
	cd moulinette && env -u VIRTUAL_ENV uv run moulinette_eval dump swebench --output ../cache/swebench_task.json

get-task-both: get-task-swebench get-task-mbpp

run-mbpp:
	cd $(SRC) && env -u VIRTUAL_ENV uv run python -m agent_mbpp --model-name "$(MODEL_NAME)" --provider-url "$(PROVIDER_URL)"

run-swebench:
	cd $(SRC) && env -u VIRTUAL_ENV uv run python -m agent_swebench --model-name "$(MODEL_NAME)" --provider-url "$(PROVIDER_URL)"

benchmark-swebench:
	@test -n "$(MODEL_NAME)" -a -n "$(PROVIDER_URL)" || { echo 'Usage: make benchmark-swebench MODEL_NAME=<model> PROVIDER_URL=<URL>'; exit 2; }
	env -u VIRTUAL_ENV uv run benchmark_swebench.py --model-name "$(MODEL_NAME)" --provider-url "$(PROVIDER_URL)"

lint:
	env -u VIRTUAL_ENV uv run flake8 . $(FLAKE8_EXCLUDE)
	env -u VIRTUAL_ENV uv run mypy . $(MYPY_EXCLUDE)

moulinette-mbpp:
	@test -n "$(MODEL_NAME)" -a -n "$(PROVIDER_URL)" || { echo 'Usage: make moulinette-mbpp MODEL_NAME=<model> PROVIDER_URL=<URL>'; exit 2; }
	cd moulinette && env -u VIRTUAL_ENV DOCKER_HOST="$$(docker context inspect --format '{{.Endpoints.docker.Host}}')" unshare --user --map-root-user ./quickstart.sh mbpp --student-path ../student --model-name "$(MODEL_NAME)" --provider-url "$(PROVIDER_URL)"

moulinette-swe:
	@test -n "$(MODEL_NAME)" -a -n "$(PROVIDER_URL)" || { echo 'Usage: make moulinette-swe MODEL_NAME=<model> PROVIDER_URL=<URL>'; exit 2; }
	cd moulinette && env -u VIRTUAL_ENV DOCKER_HOST="$$(docker context inspect --format '{{.Endpoints.docker.Host}}')" unshare --user --map-root-user ./quickstart.sh swebench --student-path ../student --model-name "$(MODEL_NAME)" --provider-url "$(PROVIDER_URL)"

sandbox-test:
	cd $(SRC) && env -u VIRTUAL_ENV uv run ../tests/sandbox_tests.py

lint-strict: install
	env -u VIRTUAL_ENV uv run flake8 . $(FLAKE8_EXCLUDE)
	env -u VIRTUAL_ENV uv run mypy . --strict $(MYPY_EXCLUDE)

mcp-tools-test:
	PYTHONPATH=. TESTBED_PATH=/tmp uv run python tests/mcp_tools_tests.py

test:
	cd $(SRC) && env -u VIRTUAL_ENV uv run ../tests/sandbox_tests.py
	PYTHONPATH=. TESTBED_PATH=/tmp uv run python tests/mcp_tools_tests.py

clean:
	uv clean
	rm -rf $(CACHE)
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -exec rm -rf {} +
	find . -type d -name ".venv" -exec rm -rf {} +