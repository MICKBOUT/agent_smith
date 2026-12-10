*This project has been created as part of the 42 curriculum by pdauga, mboutte.*

# Agent Smith

## Description

Agent Smith is an autonomous coding-agent framework for solving programming
tasks in two benchmarks:

- **MBPP**: implement a Python function and verify it against assertions.
- **SWE-bench**: inspect a repository, modify source code, run tests, and
  submit a valid git patch.

The agent follows a `Thought -> Code -> Observation` loop. A model generates
Python code, the code is executed in a restricted sandbox, MCP tools provide
controlled access to files and tests, and the resulting observations are sent
back to the model. The loop ends only when the sandbox receives `final_answer`.

The repository contains the student implementation, a local evaluation
toolchain, Docker-backed SWE-bench support, sandbox examination tests, and
model benchmark traces.

## System Architecture

```text
LLM provider
    |
    v
Agent orchestrator
Thought -> code extraction -> sandbox namespace -> observation
    |                              |
    |                              v
    |                         MCP client
    |                              |
    |                    stdio or HTTP transport
    |                              |
    |                              v
    |                         MCP server
    |                          tools/resources/prompts
    |
    v
SolutionOutput JSON
```

- `student/agent_mbpp` runs the MBPP loop.
- `student/agent_swebench` runs the SWE-bench loop.
- `student/common` contains provider calls, prompting, models, configuration,
  metrics, and result generation.
- `student/sandbox` starts the isolated execution environment and dynamically
  exposes MCP tools.
- `mcp_tools_mbpp.py` provides MBPP test execution.
- `mcp_tools_swebench.py` provides repository search, editing, testing,
  command execution, and patch retrieval.
- `moulinette` dumps benchmark tasks and validates solutions and metrics.
- `exams` contains the sandbox, MBPP, SWE-bench, and anti-cheat examinations.
- `benchmark_results` contains saved benchmark summaries and solution traces.

## Agent Loop

Each turn:

1. The system prompt describes the task and the connected MCP tool manual.
2. The model returns one Python code block.
3. The code is extracted and sent to the sandbox.
4. MCP calls made by that code are forwarded to the configured MCP server.
5. The sandbox output or tool result becomes the next observation.
6. Metrics, the raw model response, extracted code, and sandbox output are
   recorded.

The agent has separate limits for MBPP and SWE-bench. MBPP allows 10 iterations,
6,000 cumulative input tokens, 1,500 output tokens, and 120 seconds.
SWE-bench allows 30 iterations, 300,000 cumulative input tokens, 10,000 output
tokens, and 900 seconds.

`final_answer(value)` is a sandbox built-in, not an MCP tool. MBPP submits
Python source code. SWE-bench submits `get_patch()` as a unified git diff.

## Sandbox Design

The sandbox uses an allowlist for imports, directories, and builtins. The
default configuration authorizes common standard-library modules and restricts
file access to `/testbed` and `/tmp/agent`. It also enforces execution timeout
and memory limits.

Additional restrictions include:

- blocked imports and dangerous builtins;
- no network access;
- per-execution timeout and memory limits;
- explicit feedback for missing or malformed code, timeout, truncation,
  syntax errors, and tool failures;
- dynamic discovery of tools, resources, resource templates, and prompts;
- support for MCP over stdio and streamable HTTP;
- interactive REPL mode and `exit` or EOF handling.

Example configuration:

```json
{
  "authorized_imports": ["math", "collections", "re", "json", "itertools"],
  "allowed_directories": ["/testbed", "/tmp/agent"],
  "max_execution_time_seconds": 30,
  "max_memory_mb": 512
}
```

See [student/sandbox_config.example.json](student/sandbox_config.example.json)
for the complete example.

## MCP Tools

The MBPP server exposes `run_tests(code, test_list)`, which runs the candidate
against assertion tests in an isolated sandbox.

The SWE-bench server exposes the mandatory repository tools:

| Tool | Purpose |
|---|---|
| `read_file` | Read numbered file lines |
| `edit_file` | Replace one exact, unambiguous source fragment |
| `list_files` | List repository files by glob pattern |
| `search_code` | Search text or regular expressions in files |
| `search_function_or_class_definition_in_code` | Find Python definitions |
| `find_references` | Find usages of a symbol |
| `run_tests` | Run the task evaluation script |
| `get_patch` | Return the repository's unified git diff |
| `run_command` | Execute a command in the task workspace |

The MCP tools are independent from the Python sandbox: tool actions happen
outside the sandbox and are not subject to the sandbox execution timeout.

## Requirements

- Linux
- Python 3.10
- `uv`
- Docker for SWE-bench and Docker-backed validation
- Network access to an OpenAI-compatible LLM API
- A free-tier API key supplied through environment variables

The student agent requires Python `>=3.10,<3.11` and has its own environment.
Moulinette is a separate project requiring Python `>=3.10`; the Makefile uses
Python 3.12 for it by default.

## Installation

From the repository root:

```bash
make install
cd moulinette && uv sync --python 3.12
```

Create a `.env` file at the repository root or export variables in the shell:

```dotenv
API_KEYS=first-key,second-key
# API_KEY and provider-specific keys are also supported by the key loader.
```

API keys must never be committed. `API_KEYS` can contain multiple comma-separated
keys for internal rotation.

## Usage

### Run one MBPP task

```bash
make get-task-mbpp
make run-mbpp \
  MODEL_NAME="model/name" \
  PROVIDER_URL="https://provider.example/v1"

cd moulinette
uv run --python 3.12 moulinette_eval validate mbpp \
  ../cache/mbpp_task.json ../cache/mbpp_solution.json
```

The direct CLI is also available:

```bash
cd student
uv run python -m agent_mbpp \
  --task-file ../cache/mbpp_task.json \
  --output ../cache/mbpp_solution.json \
  --model-name "model/name" \
  --provider-url "https://provider.example/v1"
```

### Run one SWE-bench task

```bash
make get-task-swebench
make run-swebench \
  MODEL_NAME="model/name" \
  PROVIDER_URL="https://provider.example/v1"

cd moulinette
uv run --python 3.12 moulinette_eval validate swebench \
  ../cache/swebench_task.json ../cache/swebench_solution.json
```

The direct CLI is:

```bash
cd student
uv run python -m agent_swebench \
  --task-file ../cache/swebench_task.json \
  --output ../cache/swebench_solution.json \
  --model-name "model/name" \
  --provider-url "https://provider.example/v1"
```

### Interactive sandbox

```bash
cd student
uv run sandbox
uv run sandbox sandbox_config.example.json
uv run sandbox --mcp-stdio "python ../mcp_tools_mbpp.py" sandbox_config.example.json
uv run sandbox --mcp-server http://localhost:18080/mcp sandbox_config.example.json
```

Enter `exit` or press Ctrl+D to leave the REPL.

### Evaluation and linting

```bash
make lint

./exams/exam_sandbox.sh \
  --student-path ./student \
  --moulinette-path ./moulinette \
  --env-file /path/to/.env

./exams/exam_mbpp.sh \
  --student-path ./student \
  --moulinette-path ./moulinette \
  --env-file /path/to/.env

./exams/exam_swebench.sh \
  --student-path ./student \
  --moulinette-path ./moulinette \
  --env-file /path/to/.env
```

The benchmark runner can compare one provider/model pair across the recorded
SWE-bench task set:

```bash
make benchmark-swebench \
  MODEL_NAME="model/name" \
  PROVIDER_URL="https://provider.example/v1"
```

## Benchmark Results

The project includes a complete SWE-bench model report in
[BENCHMARK_REPORT.md](BENCHMARK_REPORT.md). It covers ten model configurations
across Google Generative Language and OpenRouter, seven fixed SWE-bench tasks,
provider reliability, intermediary metrics, and a DeepSeek reasoning-recovery
ablation.

On the report's fixed seven-task set, the DeepSeek V4 Flash treatment
configuration achieved the best subject-compliant result: **6/7 tasks passed**.
Gemini 3.6 Flash achieved **5/7** and was the lower-output fallback. These are
development results from a small, changing-code sample; they should be repeated
with a pinned revision before stronger claims.

Raw traces and `solution.json` artifacts are stored under
[benchmark_results/runs/](benchmark_results/runs/). The fixed task inputs are in
[benchmark_results/tasks/](benchmark_results/tasks/).

## Resources

- [Python 3.10 documentation](https://docs.python.org/3.10/)
- [uv documentation](https://docs.astral.sh/uv/)
- [FastMCP documentation](https://gofastmcp.com/)
- [Model Context Protocol specification](https://modelcontextprotocol.io/)
- [OpenAI API Python client](https://github.com/openai/openai-python)
- [Pydantic documentation](https://docs.pydantic.dev/)
- [Docker documentation](https://docs.docker.com/)
- [SWE-bench](https://www.swebench.com/)
- [MBPP dataset](https://github.com/google-research/google-research/tree/master/mbpp)

### AI Use

AI-assisted tools were used to design and debug the agent loop, model provider
abstraction, sandbox/MCP integration, benchmark prompts, examination scripts,
and documentation. Generated code and text were reviewed, adapted, and tested
against the repository's own exams and benchmarks. Final implementation choices,
prompt changes, security trade-offs, and benchmark interpretations remain
under human review.

The agent itself must solve tasks through repository exploration and testing.
It must not retrieve upstream solutions, patches, issues, pull requests, or
other oracle sources.
