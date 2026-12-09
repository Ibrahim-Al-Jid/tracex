"""A catalogue entry whose pricing is refused is still offered, unpriced, and the log says why."""

from __future__ import annotations

import logging

import pytest

from tracex.intelligence.models.catalogue import priced
from tracex.intelligence.models.selector import ModelProfile

BASE = ModelProfile(max_output_tokens=1000, timeout_seconds=30, allow_temperature=False)
LOGGER = "tracex.intelligence.models.catalogue"


def test_a_usable_listing_is_priced_and_logs_nothing(caplog):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        out = priced(BASE, {"prompt": "0.000001", "completion": "0.000002"}, "a/b")
    assert out.input_cost_per_million_tokens == 1 and out.output_cost_per_million_tokens == 2
    assert caplog.text == ""


@pytest.mark.parametrize("pricing", [
    {"prompt": "0.000001", "completion": "0.000002", "request": "0.01"},
    {"prompt": "-1", "completion": "0"},
    {"prompt": "NaN", "completion": "0"},
    {"prompt": "0.000001"},
])
def test_a_refused_listing_stays_unpriced_and_names_the_model(pricing, caplog):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        out = priced(BASE, pricing, "vendor/model-x")
    assert out == BASE
    assert "vendor/model-x" in caplog.text and "unpriced" in caplog.text


def test_a_listing_with_no_pricing_is_unpriced_without_a_warning(caplog):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert priced(BASE, None, "vendor/model-y") == BASE
    assert caplog.text == ""
