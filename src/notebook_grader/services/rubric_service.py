import math
from pathlib import Path

import yaml

from ..config.settings import PROJECT_ROOT


ROOT = PROJECT_ROOT
RUBRICS_DIR = ROOT / "rubrics"
# Bundled samples users can download and edit. Grading always uses the YAML uploaded from the UI.
DEFAULT_RUBRIC_PATH = RUBRICS_DIR / "diabetes_linear_regression.yaml"
SAMPLE_TEMPLATE_PATH = RUBRICS_DIR / "example_custom_usecase.yaml"


class RubricError(ValueError):
    """Raised when a rubric YAML file is invalid."""


def _as_bool(value, default, field_name):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise RubricError(f"'{field_name}' must be a boolean")


def _as_number(value, field_name, minimum=None, maximum=None):
    if isinstance(value, bool):
        raise RubricError(f"'{field_name}' must be a number, not a boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RubricError(f"'{field_name}' must be a number") from exc
    if not math.isfinite(number):
        raise RubricError(f"'{field_name}' must be a finite number")
    if minimum is not None and number < minimum:
        raise RubricError(f"'{field_name}' must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise RubricError(f"'{field_name}' must be <= {maximum}")
    return number


def scale_hidden_tests_to_total(rubric, total=100.0):
    """Redistribute hidden-test points so they sum to ``total`` (used when graphs are off)."""
    tests = rubric["hidden_tests"]
    current = sum(test["points"] for test in tests)
    if current <= 0:
        raise RubricError("Hidden tests must have a positive point total to scale to 100")
    factor = float(total) / current
    for test in tests:
        test["points"] = test["points"] * factor
    rubric["hidden_points"] = float(total)
    rubric["graph_points"] = 0.0
    rubric["graph_tests"] = {
        **rubric["graph_tests"],
        "enabled": False,
        "max_points": 0.0,
    }
    rubric["total_points"] = float(total)
    return rubric


def graphs_are_active(rubric):
    return bool(rubric["graph_tests"].get("enabled")) and float(rubric["graph_tests"].get("max_points", 0)) > 0


def normalize_rubric(data):
    if not isinstance(data, dict):
        raise RubricError("Rubric root must be a mapping/object")

    hidden_tests_raw = data.get("hidden_tests")
    if not isinstance(hidden_tests_raw, list) or not hidden_tests_raw:
        raise RubricError("'hidden_tests' must be a non-empty list")

    hidden_tests = []
    for index, item in enumerate(hidden_tests_raw, start=1):
        if not isinstance(item, dict):
            raise RubricError(f"hidden_tests[{index}] must be a mapping")
        name = str(item.get("name") or "").strip()
        expression = str(item.get("expression") or "").strip()
        if not name:
            raise RubricError(f"hidden_tests[{index}].name is required")
        if not expression:
            raise RubricError(f"hidden_tests[{index}].expression is required")
        points = _as_number(item.get("points", 0), f"hidden_tests[{index}].points", minimum=0)
        hidden_tests.append({"name": name, "points": points, "expression": expression})

    graph_raw = data.get("graph_tests") or {}
    if not isinstance(graph_raw, dict):
        raise RubricError("'graph_tests' must be a mapping when provided")

    rubric = {
        "id": str(data.get("id") or "").strip(),
        "name": str(data.get("name") or "Custom rubric").strip(),
        "description": str(data.get("description") or "").strip(),
        "hands_on_file": str(data.get("hands_on_file") or "").strip(),
        "dataset": str(data.get("dataset") or "").strip(),
        "pass_percentage": _as_number(data.get("pass_percentage", 70), "pass_percentage", minimum=0, maximum=100),
        "timeout_seconds": int(
            _as_number(data.get("timeout_seconds", 120), "timeout_seconds", minimum=1, maximum=3600)
        ),
        "hidden_tests": hidden_tests,
        "graph_tests": {
            "enabled": _as_bool(
                graph_raw.get("enabled"), True, "graph_tests.enabled"
            ),
            "max_points": _as_number(graph_raw.get("max_points", 20), "graph_tests.max_points", minimum=0),
            "pass_threshold": _as_number(
                graph_raw.get("pass_threshold", 0.45),
                "graph_tests.pass_threshold",
                minimum=0,
                maximum=1,
            ),
        },
    }

    library_raw = data.get("rubric_library") or []
    if not isinstance(library_raw, list):
        raise RubricError("'rubric_library' must be a list when provided")
    rubric["active_rubric_id"] = str(data.get("active_rubric_id") or rubric["id"]).strip()
    rubric["rubric_library"] = []
    for index, item in enumerate(library_raw, start=1):
        if not isinstance(item, dict):
            raise RubricError(f"rubric_library[{index}] must be a mapping")
        nested = normalize_rubric(
            {
                key: value
                for key, value in item.items()
                if key not in {"rubric_library", "active_rubric_id"}
            }
        )
        nested["id"] = str(item.get("id") or f"rubric-{index}").strip()
        rubric["rubric_library"].append(nested)

    # No graphs configured → hidden tests alone are worth 100.
    if not graphs_are_active(rubric):
        return scale_hidden_tests_to_total(rubric, total=100.0)

    rubric["hidden_points"] = sum(test["points"] for test in hidden_tests)
    rubric["graph_points"] = float(rubric["graph_tests"]["max_points"])
    rubric["total_points"] = rubric["hidden_points"] + rubric["graph_points"]
    return rubric


def prepare_rubric_for_reference(rubric, reference_has_plot_outputs):
    """
    If graph testing is enabled in YAML but the reference notebook has no PNG plots,
    disable graphs and scale hidden tests to 100 so the total remains 100.
    """
    import copy

    active = copy.deepcopy(rubric)
    if graphs_are_active(active) and not reference_has_plot_outputs:
        return scale_hidden_tests_to_total(active, total=100.0)
    return active


def parse_rubric_yaml_bytes(content):
    """Parse a UTF-8 YAML rubric document without changing user-entered values."""
    try:
        text = content.decode("utf-8") if isinstance(content, (bytes, bytearray)) else str(content)
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RubricError(f"Invalid YAML: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise RubricError("Rubric file must be UTF-8 text") from exc


def load_rubric_from_bytes(content):
    return normalize_rubric(parse_rubric_yaml_bytes(content))


def load_rubric_from_path(path=None):
    rubric_path = Path(path) if path else DEFAULT_RUBRIC_PATH
    if not rubric_path.exists():
        raise RubricError(f"Rubric file not found: {rubric_path}")
    return load_rubric_from_bytes(rubric_path.read_bytes())


def rubric_public_summary(rubric):
    return {
        "name": rubric["name"],
        "description": rubric["description"],
        "active_rubric_id": rubric.get("active_rubric_id", ""),
        "rubric_library": rubric.get("rubric_library", []),
        "hands_on_file": rubric.get("hands_on_file", ""),
        "dataset": rubric.get("dataset", ""),
        "pass_percentage": rubric["pass_percentage"],
        "timeout_seconds": rubric["timeout_seconds"],
        "hidden_test_count": len(rubric["hidden_tests"]),
        "hidden_points": rubric["hidden_points"],
        "graph_enabled": rubric["graph_tests"]["enabled"],
        "graph_points": rubric["graph_points"],
        "total_points": rubric["total_points"],
    }
