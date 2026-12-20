"""The `observatory` command line."""

import typer

app = typer.Typer(
    help="Observatory: test open-weight models on one workload of your app, with evidence.",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """Observatory: test open-weight models on one workload of your app, with evidence."""
