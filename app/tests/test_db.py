"""Check Base62 boundaries and the largest PostgreSQL sequence value."""

import pytest

from app.src.short_codes import encode_base62


@pytest.mark.parametrize("value, expected", [(0, "0"), (10, "A"), (61, "z"), (62, "10"), (3844, "100")])
def test_encode_base62(value, expected):
    assert encode_base62(value) == expected


def test_encode_max_sequence_value():
    assert encode_base62(2**63 - 1) == "AzL8n0Y58m7"


def test_negative_sequence_value_is_rejected():
    with pytest.raises(ValueError):
        encode_base62(-1)
