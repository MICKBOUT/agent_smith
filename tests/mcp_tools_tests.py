import unittest
import tempfile
from pathlib import Path
import os
import subprocess
from unittest.mock import patch
import mcp_tools_swebench
from mcp_tools_swebench import (
    read_file,
    edit_file,
    list_files,
    search_code,
    search_function_or_class_definition_in_code,
    run_command,
    run_tests,
)


class MCPToolsTests(unittest.TestCase):
    def setUp(self):
        """
        Create a fake temporary directory for tests.
        .
        ├── README.md
        ├── src
        │   ├── calculator.py
        │   └── __init__.py
        └── tests
            └── test_calculator.py
        """
        self.test_dir = tempfile.TemporaryDirectory()
        self.repo_path = Path(self.test_dir.name)

        (self.repo_path / "README.md").write_text("# My Project\n", encoding="utf-8")

        self.src_dir = self.repo_path / "src"
        self.src_dir.mkdir()
        (self.src_dir / "__init__.py").write_text("", encoding="utf-8")
        (self.src_dir / "calculator.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a + b\n",
            encoding="utf-8"
        )

        self.tests_dir = self.repo_path / "tests"
        self.tests_dir.mkdir()
        (self.tests_dir / "test_calculator.py").write_text(
            "import unittest\n"
            "from src.calculator import add\n\n"
            "class TestCalc(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8"
        )

    def tearDown(self):
        """run after each tests, clean the temporary directory"""
        self.test_dir.cleanup()

    def test_read_file(self):
        print("\x1b[92m\n\n[TEST] read_file()\x1b[0m")
        test_content = [
            (
                "1: # My Project\n",
                read_file(f"{self.test_dir.name}/README.md", 1, 99)
            ),
            (
                "1: def add(a: int, b: int) -> int:\n"
                "2:     return a + b\n",
                read_file(f"{self.repo_path}/src/calculator.py/", 1, 2)
            ),
        ]

        for i, (expected, test) in enumerate(test_content, start=1):
            self.assertEqual(expected, test)
            print(f"\x1b[32mTEST {i} - PASS \x1b[0m")

        with self.assertRaises(FileNotFoundError):
            print(f"\x1b[32mTEST {i + 1} - PASS \x1b[0m")
            read_file("unknown", 1, 1)

        with self.assertRaises(ValueError):
            print(f"\x1b[32mTEST {i + 2} - PASS \x1b[0m")
            read_file(self.repo_path / "README.md", 1, -2)

    def test_edit_file(self):
        print("\x1b[92m\n\n[TEST] edit_file()\x1b[0m")

        result = edit_file(
            self.repo_path / "README.md", "My Project", "My Edited Project"
        )
        self.assertIn("Updated", result)
        new_file = (self.repo_path / "README.md").read_text().splitlines()[0]
        self.assertEqual("# My Edited Project", new_file)
        print("\x1b[32mTEST 1 - PASS \x1b[0m")

        edit_file(self.tests_dir / "test_calculator.py", "import unittest\n", "")
        new_file = (self.tests_dir / "test_calculator.py").read_text().splitlines()[0]
        self.assertNotEqual("import unittest\n", new_file)
        print("\x1b[32mTEST 2 - PASS \x1b[0m")

        with self.assertRaises(ValueError):
            edit_file(self.repo_path / "README.md", "fiwfhu", "new")

        print("\x1b[32mTEST 3 - PASS \x1b[0m")

        with self.assertRaises(OSError):
            edit_file("unknown", "old", "new")

        print("\x1b[32mTEST 4 - PASS \x1b[0m")

    def test_list_files(self):
        print("\x1b[92m\n\n[TEST] list_files()\x1b[0m")
        test_content = [
            (
                "\n".join(f"{self.tests_dir.resolve()}/" + file for file in os.listdir(self.tests_dir)),
                list_files(directory=self.tests_dir, pattern="*.py")
            ),
            (
                "\n".join(f"{self.src_dir.resolve()}/" + file for file in os.listdir(self.src_dir)),
                list_files(directory=self.src_dir, pattern="*")
            )
        ]

        for i, (expected, test) in enumerate(test_content, start=1):
            self.assertEqual(expected, test)
            print(f"\x1b[32mTEST {i} - PASS \x1b[0m")

    def test_search_code(self):
        print("\x1b[92m\n\n[TEST] search_code()\x1b[0m")
        print()

        test_content = [
            (
                search_code("return", "*calculator.py"),
                f"{str(self.src_dir)}/calculator.py:2     return a + b\n"
            ),
            (
                search_code("#", "*.md"),
                f"{self.repo_path}/README.md:1 # My Project\n"
            )
        ]

        for i, (expected, test) in enumerate(test_content, start=1):
            self.assertEqual(expected, test)
            print(f"\x1b[32mTEST {i} - PASS \x1b[0m")

    def test_search_code_matches_relative_patterns(self):
        with patch.object(mcp_tools_swebench, "WORKDIR", self.repo_path):
            source_match = search_code("return", "src/*.py")
            test_match = search_code("test_add", "test_*.py")

        self.assertEqual(
            source_match,
            f"{self.src_dir}/calculator.py:2     return a + b\n",
        )
        self.assertEqual(
            test_match,
            f"{self.tests_dir}/test_calculator.py:5"
            "     def test_add(self):\n",
        )

    def test_search_function_or_class_definition_in_code(self):
        print("\x1b[92m\n\n[TEST] search_function_or_class_definition_in_code()\x1b[0m")
        test_content = [
            (
                search_function_or_class_definition_in_code("TestCalc"),
                f"{self.tests_dir}/test_calculator.py:4 class TestCalc(unittest.TestCase):\n"
            ),
            (
                search_function_or_class_definition_in_code("test_add"),
                f"{self.tests_dir}/test_calculator.py:5     def test_add(self):\n"

            )
        ]

        for i, (expected, test) in enumerate(test_content, start=1):
            self.assertEqual(expected, test)
            print(f"\x1b[32mTEST {i} - PASS \x1b[0m")

    def test_run_command(self):
        print("\x1b[92m\n\n[TEST] run_command()\x1b[0m")
        test_content = [
            (
                f"cd {str(self.repo_path)}; tree -a",
                run_command("tree", workdir=str(self.repo_path))[0]
            ),
            (
                f"cd {str(self.repo_path)}; python3 -c 'for i in range(8): print(i)'",
                run_command(
                    "python3 -c 'for i in range(8): print(i)'",
                    workdir=str(self.repo_path),
                )[0]
            )
        ]

        for i, (command, test) in enumerate(test_content, start=1):
            expected_result = subprocess.run(command, shell=True, capture_output=True).stdout.decode("utf-8")
            self.assertEqual(expected_result, test)
            print(f"\x1b[32mTEST {i} - PASS \x1b[0m")

    def test_run_tests_executes_task_script(self):
        script = "pytest -q"
        expected = ("passed", "", 0)
        with patch.object(mcp_tools_swebench, "WORKDIR", self.repo_path):
            with patch.dict(
                os.environ,
                {
                    "SWEBENCH_EVAL_SCRIPT": script,
                    "SWEBENCH_CONTAINER_ID": "test-container",
                },
            ):
                with patch.object(
                    mcp_tools_swebench, "run_command", return_value=expected
                ) as run:
                    self.assertEqual(run_tests(), expected)

        run.assert_called_once_with(
            f"bash -lc {mcp_tools_swebench.shlex.quote(script)}",
            workdir=str(self.repo_path),
        )

    def test_run_tests_requires_task_script(self):
        with patch.dict(os.environ, {"SWEBENCH_EVAL_SCRIPT": ""}):
            with self.assertRaisesRegex(RuntimeError, "SWEBENCH_EVAL_SCRIPT"):
                run_tests()

    def test_run_tests_requires_a_task_container(self):
        with patch.dict(
            os.environ,
            {
                "SWEBENCH_EVAL_SCRIPT": "pytest -q",
                "SWEBENCH_CONTAINER_ID": "",
                "SWEBENCH_IMAGE": "",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "Docker container or image"):
                run_tests()


if __name__ == "__main__":
    unittest.main()
