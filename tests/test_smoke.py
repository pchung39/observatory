from typer.testing import CliRunner

import observatory
from observatory.cli import app


def test_package_has_version() -> None:
    assert observatory.__version__


def test_cli_help_runs() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Observatory" in result.output
