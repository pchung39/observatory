"""Which files discovery reads, and which it leaves alone (M6.1)."""

from pathlib import Path

from observatory.discovery.walk import walk


def write(root: Path, rel: str, text: str = "x = 1\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_only_relevant_source_is_read(tmp_path: Path) -> None:
    for rel in ("app/main.py", "tests/test_main.py", "node_modules/pkg/x.py",
                ".venv/lib/site.py", "venv/lib/b.py", ".git/hooks/h.py",
                ".observatory/cases/lookup.yaml", ".observatory/offline/x.py", ".env",
                ".env.local", "config/secrets.py", "config/credentials.py", "keys/server.pem",
                "logs/a.log", "logs/b.log", "data/rows.csv", "README.md",
                "build/lib/app.py", "__pycache__/main.cpython-311.pyc"):
        write(tmp_path, rel)
    write(tmp_path, "app/huge.py", "x = 1\n" * 200_000)
    found = walk(tmp_path)
    assert found.files == ["app/main.py", "tests/test_main.py"]
    assert found.skipped["dependencies or build output"] == [
        ".venv", "build", "node_modules", "venv"]
    assert found.skipped["Observatory outputs and answer keys"] == [".observatory"]
    assert found.skipped["possible secrets"] == [
        ".env", ".env.local", "config/credentials.py", "config/secrets.py", "keys/server.pem"]
    assert found.skipped["over 1 MB"] == ["app/huge.py"]
    assert found.data == {"logs": 2, "data": 1}


def test_an_empty_repo_reads_nothing(tmp_path: Path) -> None:
    found = walk(tmp_path)
    assert found.files == [] and found.data == {}


def test_symlinks_out_of_the_repo_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    write(outside, "leak.py")
    repo = tmp_path / "repo"
    write(repo, "app/main.py")
    (repo / "linked").symlink_to(outside, target_is_directory=True)
    assert walk(repo).files == ["app/main.py"]


def test_a_fact_has_a_status_and_round_trips_as_json() -> None:
    import pytest
    from pydantic import ValidationError

    from observatory.discovery.inventory import Fact
    fact = Fact(value="frontier-model", status="unknown", cite=["app/lookup.py:21"],
                note="LOOKUP_MODEL decides at runtime")
    assert Fact.model_validate_json(fact.model_dump_json()) == fact
    with pytest.raises(ValidationError):
        Fact(value="x", status="probably")  # type: ignore[arg-type]
