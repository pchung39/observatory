"""Render one run as a single offline HTML file (SPEC §11).

Everything comes from summary.summarize(), the same source as the CLI summary.
Autoescaping is on: model output is untrusted text and must never become markup.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from observatory.store import Store
from observatory.summary import summarize

_TEMPLATES = Path(__file__).parent / "templates"


def _ms(v: float | None) -> str:
    if v is None:
        return "-"
    return f"{v / 1000:.2f}s" if v >= 1000 else f"{v:.0f}ms"


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.0f}%"


def _pts(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:+.0f} pts"


def _money(v: float | None) -> str:
    if v is None:
        return "-"
    return f"${v:.4f}" if v < 1 else f"${v:,.2f}"


def _usd(v: float | None) -> str:
    """Workload amounts: cents, except sub-cent values."""
    if v is None:
        return "-"
    return f"${v:,.2f}" if v == 0 or abs(v) >= 0.01 else f"${v:.4f}"


def _ratio(v: float | None) -> str:
    return "-" if v is None else f"{v:.2f}x"


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(_TEMPLATES),
                      autoescape=select_autoescape(["html", "j2"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters.update(ms=_ms, pct=_pct, pts=_pts, money=_money, usd=_usd, ratio=_ratio,
                       tojson_pretty=lambda v: json.dumps(v, indent=None, sort_keys=True))
    return env


def latest_run_id(store: Store) -> str | None:
    row = store.conn.execute(
        "select run_id from trial_run order by created_at desc, rowid desc limit 1").fetchone()
    return row[0] if row else None


def render_report(store: Store, run_id: str, out: Path | None = None) -> Path:
    summ = summarize(store, run_id)
    out = out or store.dir / f"report-{run_id}.html"

    def rel(p: str) -> str:
        return Path(os.path.relpath(Path(p).resolve(), out.parent.resolve())).as_posix()

    failures = [a for s in summ.setups.values() for a in s.attempts if not a.passed]
    html = _env().get_template("report.html.j2").render(s=summ, failures=failures, rel=rel)
    out.write_text(html)
    return out
