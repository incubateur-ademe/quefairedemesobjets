"""Webapp models can only be imported once Django is set up.

Pytest sets Django up before any test runs, so a DAG function importing a
model before its own django_setup_full() call passes the tests and only
fails in Airflow, hence this static check.
"""

import ast
from pathlib import Path

DAGS_DIR = Path(__file__).resolve().parents[2]
WEBAPP_PACKAGES = {"core", "data", "qfdmd", "qfdmo", "search", "stats"}


def imports_before_django_setup(source: str) -> list[str]:
    """Webapp imports placed before django_setup_full() in the same function"""
    found = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        setup_lines = [
            node.lineno
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "django_setup_full"
        ]
        if not setup_lines:
            continue
        found += [
            f"line {node.lineno}: {node.module}"
            for node in ast.walk(function)
            if isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.split(".")[0] in WEBAPP_PACKAGES
            and node.lineno < min(setup_lines)
        ]
    return found


def test_detects_import_before_django_setup():
    source = """
def task():
    from data.models.suggestion import SuggestionCohorte
    from utils.django import django_setup_full

    django_setup_full()
"""
    assert imports_before_django_setup(source) == ["line 3: data.models.suggestion"]


def test_accepts_import_after_django_setup():
    source = """
def task():
    from utils.django import django_setup_full

    django_setup_full()

    from data.models.suggestion import SuggestionCohorte
"""
    assert imports_before_django_setup(source) == []


def test_dags_import_webapp_models_after_django_setup():
    errors = {
        str(path.relative_to(DAGS_DIR)): found
        for path in DAGS_DIR.rglob("*.py")
        if "tests" not in path.relative_to(DAGS_DIR).parts
        and (found := imports_before_django_setup(path.read_text()))
    }
    assert errors == {}
