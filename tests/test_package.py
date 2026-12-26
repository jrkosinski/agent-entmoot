"""The package as installed."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import council_of_the_wise

ROOT = Path(__file__).resolve().parents[1]


def test_version_is_the_declared_one() -> None:
    with (ROOT / "pyproject.toml").open("rb") as file:
        declared = tomllib.load(file)["project"]["version"]
    assert council_of_the_wise.__version__ == declared


def test_the_package_ships_its_types() -> None:
    assert (Path(council_of_the_wise.__file__).parent / "py.typed").exists()


def test_changelog_has_an_unreleased_section() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## \[Unreleased\]", changelog, flags=re.MULTILINE)


def test_each_model_backend_has_its_extra() -> None:
    import tomllib

    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert "agents-commons[pod]>=0.1,<0.2" in project["dependencies"]
    extra = project["optional-dependencies"]["pydantic-ai"]
    assert extra == ["agents-commons[pydantic-ai]>=0.1,<0.2"]


def test_no_dependency_comes_from_outside_pypi() -> None:
    """Only uv reads its sources: pip would look for the same name on PyPI."""
    import tomllib

    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "sources" not in declared["tool"].get("uv", {})


def test_the_examples_placeholder_pod_is_outside_the_repo() -> None:
    from agent_commons import read_spec

    repo = Path(__file__).resolve().parents[1]
    spec = read_spec(repo / "examples" / "three-voices" / "agents" / "archivist.yaml")
    assert spec.folder is not None
    pod = (spec.folder / spec.options["pod"]).resolve()
    assert not pod.is_relative_to(repo)
