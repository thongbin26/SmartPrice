"""Physical limits of a request. Values outside TRAIN but physically possible must still pass."""
import pytest
from pydantic import ValidationError

from backend.schemas import PredictRequest

VALID = {"brand": "DEMO", "retailer": "SYNTHETIC", "collected_at": "2026-12-03",
         "ram_gb": 8, "storage_gb": 128, "battery_mah": 5000}


def failures(**changes):
    try:
        PredictRequest.model_validate(VALID | changes)
    except ValidationError as exc:
        return [(e["loc"], e["type"]) for e in exc.errors()]
    return []


@pytest.mark.parametrize("field, limit", [
    ("ram_gb", 64), ("storage_gb", 8192), ("screen_size", 15), ("resolution_width", 10000),
    ("resolution_height", 10000), ("refresh_rate", 500), ("rear_camera_mp", 500), ("front_camera_mp", 200),
    ("battery_mah", 30000), ("charging_watt", 500)])
def test_upper_limit_is_inclusive(field, limit):
    assert failures(**{field: limit}) == []
    assert failures(**{field: limit + 1}) == [((field,), "less_than_equal")]


def test_screen_smaller_than_three_inches_is_rejected():
    assert failures(screen_size=3) == []
    assert failures(screen_size=2.9) == [(("screen_size",), "greater_than_equal")]


def test_storage_is_required():
    payload = {k: v for k, v in VALID.items() if k != "storage_gb"} | {"screen_size": 6.7, "refresh_rate": 120}
    with pytest.raises(ValidationError) as caught:
        PredictRequest.model_validate(payload)
    assert [(e["loc"], e["type"]) for e in caught.value.errors()] == [(("storage_gb",), "missing")]
    assert failures(storage_gb=None) != []


def test_ram_may_be_unknown():
    assert failures(ram_gb=None, screen_size=6.1) == []
