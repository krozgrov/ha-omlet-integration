"""Input normalization for incomplete device responses."""

from datetime import time

from custom_components.omlet_smart_coop.coordinator import DataParser
from custom_components.omlet_smart_coop.fan_helpers import fan_config, parse_hhmm
from custom_components.omlet_smart_coop.services import _fmt_time_hhmm


def test_bad_fields():
    assert (
        DataParser.safe_parse({"count": "bad"}, lambda d: {"count": int(d["count"])})
        == {}
    )
    assert DataParser.safe_parse(
        {"count": "2"}, lambda d: {"count": int(d["count"])}
    ) == {"count": 2}
    assert fan_config({"configuration": None}) == {}
    assert parse_hhmm(time(9, 30)) == time(9, 30)
    assert _fmt_time_hhmm("bad") is None
    assert _fmt_time_hhmm(1) is None
