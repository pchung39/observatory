"""How big a model is, and which other sizes of the same model there are.

- A size in the name wins over the count on Hugging Face, which can include parts that do not
  write text, or count some weights twice.
- "35B-A3B" has 35B parameters and uses 3B for each token: it answers about as fast as a 3B.
- Sizes of one model share a maker, a name and a generation: Qwen3.5 9B and 27B. Qwen3.6 is another
  generation, and Qwen3 Coder was trained for another job, so a difference could come from that.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from observatory.contracts.catalog import CatalogModel

SAME_SIZE = 1.10  # an update of a model can differ this much from the one before
_UNIT = {"b": 1, "t": 1000}
_TOTAL = re.compile(r"(?<![\d.a-z])(\d+(?:\.\d+)?)([bt])(?![a-z0-9])")
_ACTIVE = re.compile(r"-a(\d+(?:\.\d+)?)b(?![a-z0-9])")
# Words that say how big it is, how it was tuned to talk, or when it came out: not which model it is
_TIER = re.compile(r"-(nano|micro|tiny|mini|small|medium|large|lite|air|flash|pro|super|ultra|"
                   r"scout|maverick|it|instruct|chat)(?![a-z0-9])")
_DATE = re.compile(r"-(\d{2}-\d{4}|\d{4})(?![\d.])")


@dataclass(frozen=True)
class Size:
    total_b: float | None  # billions of parameters; None: not published
    active_b: float | None = None  # the part used for each token, when the name says so


def _slug(m: CatalogModel) -> str:
    return m.id.split("/", 1)[-1].split(":", 1)[0].lower()


def size(m: CatalogModel) -> Size:
    # "command-r7b" is Command R in 7B, so an "r" may stand before the number
    name = re.sub(r"-r(?=\d)", "-", _slug(m))
    active = _ACTIVE.search(name)
    total = _TOTAL.search(name)
    return Size(float(total[1]) * _UNIT[total[2]] if total else m.params_b,
                float(active[1]) if active else None)


def _billions(b: float) -> str:
    return f"{round(b, 1 if b < 10 else None):,g}B" if b < 1000 else f"{b:,.0f}B"


def label(s: Size) -> str:
    """As read: "9B", or "35B, 3B active"."""
    if s.total_b is None:
        return "Size not published"
    return _billions(s.total_b) + (f", {_billions(s.active_b)} active" if s.active_b else "")


def family(m: CatalogModel) -> str | None:
    """What every size of a model has in common, or None when its name does not say enough."""
    name = _slug(m)
    sized = bool(_TOTAL.search(name))
    rest = _ACTIVE.sub("", name)
    rest = _DATE.sub("", _TIER.sub("", _TOTAL.sub("", rest)))
    rest = re.sub(r"-+", "-", rest).strip("-")
    if not rest or not (sized or re.search(r"\d", rest)):
        return None
    return f"{m.family}/{rest}"


def _alike(a: Size, b: Size) -> bool:
    assert a.total_b and b.total_b
    return a.active_b == b.active_b and \
        max(a.total_b, b.total_b) <= SAME_SIZE * min(a.total_b, b.total_b)


def siblings(m: CatalogModel, models: Iterable[CatalogModel],
             rank: Callable[[str], int] = lambda _: 0) -> list[CatalogModel]:
    """Every size of this model, itself included, smallest first. The newest stands for each size,
    except for the size of `m`, which is `m`, unless `rank` puts another one's id higher."""
    key = family(m)
    if key is None or not size(m).total_b:
        return [m]
    out = [m]
    for x in sorted((x for x in models if x.id != m.id and family(x) == key and size(x).total_b),
                    key=lambda x: (rank(x.id), x.released or date.min, x.id), reverse=True):
        if not any(_alike(size(x), size(y)) for y in out):
            out.append(x)
    return sorted(out, key=lambda x: (size(x).total_b or 0, x.id))
