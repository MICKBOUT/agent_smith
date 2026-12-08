import json
from pathlib import Path

from common.models import SandboxConfig


def load_json_template(file_path: str | Path) -> SandboxConfig | None:
    """Load a sandbox configuration JSON file.

    Args:
        file_path: the path of the config file.

    Returns:
        The loaded model, or None if the file is invalid or unavailable.
    """
    file = Path(file_path)

    try:
        with open(file, "r", encoding="utf-8") as f:
            return SandboxConfig.model_validate(json.load(f))

    except FileNotFoundError:
        print(f"FileNotFoundError : '{file}' does not exists !")
    except PermissionError:
        print(f"PermissionError : you do not have the rights to open '{file}'.")
    except IsADirectoryError:
        print(f"IsADirectoryError : '{file}' is a directory!")
    except json.JSONDecodeError as e:
        print(
            "JSONError: Invalid JSON at "
            f"line {e.lineno}, column {e.colno}."
        )
    except Exception as e:
        print(f"Error: {e}")

    return None
