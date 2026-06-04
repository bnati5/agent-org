from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_container_uses_pinned_playwright_image_and_non_root_user() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()

    assert "FROM mcr.microsoft.com/playwright/python:v1.59.0-noble" in dockerfile
    assert "USER pwuser" in dockerfile


def test_python_dependency_matches_container_playwright_version() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text()

    assert '"playwright==1.59.0"' in pyproject
