"""Regression coverage for the sustainable external probe cadence."""

import pytest

from app.external_probe_settings import (
    DEFAULT_PROBE_INTERVAL_SECONDS,
    clamp_probe_interval,
)


def test_probe_interval_has_safe_default_and_minimum():
    assert DEFAULT_PROBE_INTERVAL_SECONDS == 30
    assert clamp_probe_interval(15) == 15
    assert clamp_probe_interval(30) == 30

    with pytest.raises(ValueError, match="от 15"):
        clamp_probe_interval(1)

    with pytest.raises(ValueError, match="до 60"):
        clamp_probe_interval(61)
