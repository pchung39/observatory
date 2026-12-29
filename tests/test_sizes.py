"""A model's size, and the other sizes of the same model. The names are real ones, as OpenRouter
spells them; the counts are what Hugging Face adds up."""

from datetime import date

import pytest
from test_picks import SRC, m

from observatory.contracts.catalog import CatalogModel
from observatory.selection.sizes import family, label, siblings, size


def model(mid: str, params: float | None = None, released: date | None = None) -> CatalogModel:
    return CatalogModel.model_validate(m(mid, params, released=released) | {"sources": [SRC]})


@pytest.mark.parametrize(("mid", "counted", "total", "active", "shown"), [
    ("qwen/qwen3.5-9b", 9.65, 9, None, "9B"),
    ("qwen/qwen3.5-27b", 27.78, 27, None, "27B"),  # not "28B"
    ("qwen/qwen4-35b-a3b", 56.82, 35, 3, "35B, 3B active"),  # the count is far off its name
    ("google/gemma-4-26b-a4b-it", 25.81, 26, 4, "26B, 4B active"),
    ("tencent/hy-mt2-1.8b", 2.04, 1.8, None, "1.8B"),
    ("qwen/qwen3.8-2.4t-a95b", 2446.18, 2400, 95, "2,400B, 95B active"),
    ("deepseek/deepseek-v4.1-flash", 763.21, 763.21, None, "763B"),  # no size in the name
    ("cohere/command-r7b-12-2024", 8.03, 7, None, "7B"),
    ("mistralai/mixtral-8x22b", 140.6, 140.6, None, "141B"),  # 8x22 is not 22
    ("stepfun/step-5", None, None, None, "Size not published"),
])
def test_the_size_a_model_goes_by(mid: str, counted: float | None, total: float | None,
                                  active: float | None, shown: str) -> None:
    s = size(model(mid, counted))
    assert (s.total_b, s.active_b) == (total, active)
    assert label(s) == shown


@pytest.mark.parametrize("ids", [
    ["qwen/qwen3.5-9b", "qwen/qwen3.5-35b-a3b", "qwen/qwen3.5-397b-a17b"],
    ["mistralai/ministral-3b-2512", "mistralai/ministral-14b-2512"],
    ["google/gemma-4-31b-it", "google/gemma-4-26b-a4b-it"],
    ["openai/gpt-oss-20b", "openai/gpt-oss-120b"],
    ["deepseek/deepseek-v4-flash-0731", "deepseek/deepseek-v4-pro"],  # sizes with names
    ["z-ai/glm-5.3", "z-ai/glm-5.3-flash"],
    ["nvidia/nemotron-3-super-120b-a12b", "nvidia/nemotron-3-ultra-550b-a55b"],
])
def test_sizes_of_one_model_share_a_family(ids: list[str]) -> None:
    assert len({family(model(i, 10)) for i in ids}) == 1 and family(model(ids[0], 10))


@pytest.mark.parametrize(("a", "b"), [
    ("qwen/qwen3.5-27b", "qwen/qwen3.6-27b"),  # another generation
    ("qwen/qwen3-30b-a3b", "qwen/qwen3-coder-30b-a3b-instruct"),  # trained for another job
    ("qwen/qwen3-14b", "other/qwen3-14b"),  # someone else's version of it
    ("deepseek/deepseek-v4-flash", "deepseek/deepseek-v4.1-flash"),
])
def test_other_models_are_not_other_sizes(a: str, b: str) -> None:
    assert family(model(a, 10)) != family(model(b, 10))


def test_a_name_without_a_generation_or_a_size_has_no_family() -> None:
    """"Mistral Small" and "Mistral Large" are years apart as often as not."""
    assert family(model("mistralai/mistral-small-2603", 119)) is None


def test_siblings_go_from_small_to_large_with_the_newest_of_each_size() -> None:
    models = [model("d/deep-v4-pro", 1599, date(2026, 4, 24)),
              model("d/deep-v4-flash", 291, date(2026, 4, 24)),
              model("d/deep-v4-flash-0731", 304, date(2026, 7, 31)),
              model("d/deep-v4.1-flash", 763), model("d/deep-v4-nano", None)]
    assert [x.id for x in siblings(models[1], models)] == ["d/deep-v4-flash", "d/deep-v4-pro"], \
        "the model asked about stands for its own size, and one of unknown size has no place"
    assert [x.id for x in siblings(models[0], models)] == ["d/deep-v4-flash-0731", "d/deep-v4-pro"]


def test_two_models_as_big_but_built_differently_are_two_sizes() -> None:
    """One reads with all of itself, the other with a tenth: they cost and answer differently."""
    models = [model("q/q3-32b", 32.8), model("q/q3-30b-a3b", 30.5)]
    assert len(siblings(models[0], models)) == 2
