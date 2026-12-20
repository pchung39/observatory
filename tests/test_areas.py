import subprocess
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from observatory.areas import (
    OUTSIDE,
    ROOT,
    UNKNOWN,
    AreaDef,
    AreasConfig,
    build_repo_map,
    glob_match,
    list_repo_files,
    suggestions_yaml,
)
from observatory.cli import app


def make_repo(root: Path, files: list[str], git: bool = True, ignore: str | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for f in files:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    if ignore is not None:
        (root / ".gitignore").write_text(ignore)
    if git:
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    return root


FILES = [
    "README.md",
    "api/routes.py",
    "api/models.py",
    "ui/app.ts",
    "ui/app.test.ts",
    "docs/guide.md",
    "tests/test_api.py",
    "src/auth/login.py",
    "src/core/engine.py",
]


def test_glob_match() -> None:
    assert glob_match("src/billing/a.py", "src/billing/**")
    assert glob_match("src/billing/x/y.py", "src/billing/**")
    assert not glob_match("src/billingx/a.py", "src/billing/**")
    assert glob_match("README.md", "*.md")
    assert not glob_match("docs/a.md", "*.md")
    assert glob_match("docs/a.md", "docs/**")
    assert glob_match("docs/a.md", "**/*.md")
    assert glob_match("a.md", "**/*.md")
    assert glob_match("api/x.py", "api/?.py")


def test_list_files_respects_gitignore(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", ["a.py", "node_modules/lib/x.js", "build/out.txt"],
                     ignore="node_modules/\nbuild/\n")
    assert list_repo_files(repo) == [".gitignore", "a.py"]


def test_list_files_without_git_skips_noise(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", ["a.py", ".venv/lib/x.py", "node_modules/x.js", "pkg/b.py"],
                     git=False)
    assert list_repo_files(repo) == ["a.py", "pkg/b.py"]


def test_auto_areas_depth_1(tmp_path: Path) -> None:
    m = build_repo_map(make_repo(tmp_path / "r", FILES))
    assert set(m.areas) == {ROOT, "api", "ui", "docs", "tests", "src"}
    assert m.areas["api"].files == 2
    assert m.areas["api"].source == "auto"
    assert m.areas[ROOT].files == 1


def test_auto_areas_depth_2(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", ["packages/web/a.ts", "packages/api/b.py", "packages/c.py"])
    m = build_repo_map(repo, AreasConfig(depth=2))
    assert {"packages/web", "packages/api", "packages"} <= set(m.areas)


def test_defined_areas_first_match_wins(tmp_path: Path) -> None:
    cfg = AreasConfig(define=[
        AreaDef(name="auth", paths=["src/auth/**"], risk="high"),
        AreaDef(name="everything-src", paths=["src/**"]),
    ])
    m = build_repo_map(make_repo(tmp_path / "r", FILES), cfg)
    assert m.areas["auth"].risk == "high"
    assert m.areas["auth"].source == "defined"
    assert m.areas["everything-src"].files == 1
    assert "src" not in m.areas


def test_classify_paths(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", FILES)
    m = build_repo_map(repo)
    assert m.area_of(str(repo / "api" / "routes.py")) == "api"
    assert m.area_of("api/new_file_since_deleted.py") == "api"
    assert m.area_of(str(repo / "tests")) == "tests"
    assert m.area_of(str(repo)) == ROOT
    assert m.area_of(str(repo / "README.md")) == ROOT
    assert m.area_of("/etc/hosts") == OUTSIDE
    assert m.area_of(str(tmp_path / "other-repo" / "x.py")) == OUTSIDE
    assert m.area_of(None) == UNKNOWN
    assert m.area_of("") == UNKNOWN


def test_has_tests(tmp_path: Path) -> None:
    m = build_repo_map(make_repo(tmp_path / "r", FILES))
    assert m.areas["api"].has_tests  # mirrored: tests/test_api.py
    assert m.areas["ui"].has_tests  # inside: ui/app.test.ts
    assert m.areas["tests"].has_tests
    assert not m.areas["docs"].has_tests
    assert not m.areas["src"].has_tests


def test_languages(tmp_path: Path) -> None:
    m = build_repo_map(make_repo(tmp_path / "r", FILES))
    assert m.areas["api"].languages == ["Python"]
    assert m.areas["ui"].languages == ["TypeScript"]


def test_risk_is_suggested_never_applied(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", [*FILES, "billing/charge.py", "infra/main.tf"])
    m = build_repo_map(repo)
    assert all(a.risk is None for a in m.areas.values())
    by_name = {s.name: s for s in m.suggestions}
    assert by_name["auth"].paths == ["src/auth/**"]
    assert by_name["billing"].paths == ["billing/**"]
    assert by_name["infra"].paths == ["infra/**"]
    assert "api" not in by_name
    assert all(s.risk == "high" for s in m.suggestions)


def test_defined_risk_areas_are_not_suggested_again(tmp_path: Path) -> None:
    cfg = AreasConfig(define=[AreaDef(name="auth", paths=["src/auth/**"], risk="high")])
    m = build_repo_map(make_repo(tmp_path / "r", FILES), cfg)
    assert [s.name for s in m.suggestions] == []


def test_suggestions_yaml_is_pasteable(tmp_path: Path) -> None:
    m = build_repo_map(make_repo(tmp_path / "r", FILES))
    parsed = yaml.safe_load(suggestions_yaml(m.suggestions))
    cfg = AreasConfig(**parsed["areas"])
    assert cfg.define[0].name == "auth"
    assert cfg.define[0].risk == "high"


def test_config_rejects_bad_risk() -> None:
    with pytest.raises(ValueError):
        AreaDef(name="x", paths=["x/**"], risk="medium")


def test_cli_map(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", FILES)
    result = CliRunner().invoke(app, ["map", str(repo)])
    assert result.exit_code == 0, result.output
    assert "api" in result.output
    assert "suggested risk flags" in result.output
    assert "src/auth/**" in result.output


def test_cli_map_reads_areas_from_config(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", FILES)
    cfg = tmp_path / "trial.yaml"
    cfg.write_text(yaml.safe_dump({
        "name": "t",
        "areas": {"define": [{"name": "login", "paths": ["src/auth/**"], "risk": "high"}]},
    }))
    result = CliRunner().invoke(app, ["map", str(repo), "--config", str(cfg)])
    assert result.exit_code == 0, result.output
    assert "login" in result.output
    assert "src/auth/**" not in result.output.split("suggested")[-1]


def test_has_tests_by_module_name(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", [
        "mypkg/__init__.py", "mypkg/cli.py", "mypkg/store.py",
        "other/main.py", "docs/notes.md",
        "tests/__init__.py", "tests/test_cli.py", "tests/test_main.py",
    ])
    m = build_repo_map(repo)
    assert m.areas["mypkg"].has_tests  # tests/test_cli.py -> mypkg/cli.py
    assert not m.areas["other"].has_tests  # "main" is too generic to count
    assert not m.areas["docs"].has_tests


def test_has_tests_multiword_modules_and_ignores_data_files(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", [
        "pkg/adapters/openai_compat.py", "pkg/importers/claude_code.py",
        "samples/trial.yaml", "samples/cases.jsonl",
        "tests/test_openai_compat.py", "tests/test_import_claude_code.py", "tests/test_trial.py",
    ])
    m = build_repo_map(repo, AreasConfig(depth=2))
    assert m.areas["pkg/adapters"].has_tests
    assert m.areas["pkg/importers"].has_tests
    assert not m.areas["samples"].has_tests  # trial.yaml is data, not tested code


def test_auto_area_that_does_not_exist_is_unknown(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", [*FILES, "runs/x.json"], ignore="runs/\n")
    m = build_repo_map(repo)
    assert m.area_of(str(repo / "origin" / "main")) == UNKNOWN  # a git ref, not a folder
    assert m.area_of(str(repo / ".git" / "HEAD")) == UNKNOWN
    assert m.area_of(str(repo / "runs" / "x.json")) == UNKNOWN  # gitignored
    assert m.area_of(str(repo / "api" / "gone.py")) == "api"  # area exists; file may not


def test_defined_areas_match_even_if_absent(tmp_path: Path) -> None:
    cfg = AreasConfig(define=[AreaDef(name="legacy", paths=["old/**"])])
    m = build_repo_map(make_repo(tmp_path / "r", FILES), cfg)
    assert m.area_of(str(tmp_path / "r" / "old" / "x.py")) == "legacy"
