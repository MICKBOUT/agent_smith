import ast
import json

from common.models import MBPPTaskInput, SWEBenchTaskInput


def getTest(question: MBPPTaskInput) -> str:
    "If question.test_imports empty, this still add a new line at the start"
    str_import = "\n".join(question.test_imports)
    str_assert = "\n".join(question.test_list)
    return "\n".join((str_import, str_assert))


def addTest(code: str, question: MBPPTaskInput) -> str:
    return "\n".join((code, getTest(question)))


def sanitizeImport(modules: list[str]) -> list[str]:
    allowed: list[str] = []
    for statement in modules:
        if not statement.strip():
            continue
        try:
            parsed = ast.parse(statement)
        except SyntaxError as exc:
            raise ValueError(f"Invalid test import: {statement!r}") from exc

        if len(parsed.body) != 1:
            raise ValueError(f"Expected one import statement: {statement!r}")

        node = parsed.body[0]
        if isinstance(node, ast.Import):
            allowed.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            allowed.append(node.module)
        else:
            raise ValueError(f"Expected an absolute import statement: {statement!r}")

    return list(dict.fromkeys(allowed))


def _load_question(task_file: str) -> str:
    with open(task_file) as file:
        conetent = json.load(file)
    return conetent


def load_mbpp_question(task_file: str) -> MBPPTaskInput:
    return MBPPTaskInput.model_validate(_load_question(task_file))


def load_swe_question(task_file: str) -> SWEBenchTaskInput:
    return SWEBenchTaskInput.model_validate(_load_question(task_file))
