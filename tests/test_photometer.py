from datetime import datetime, timezone

import pytest

from pysqm.device import SQMLE, Reading
from pysqm.photometer import Photometer


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    """Skip the pause between readings."""
    monkeypatch.setattr("pysqm.photometer.time.sleep", lambda seconds: None)


def test_filtered_mean_discards_outliers():
    assert Photometer.filtered_mean([10, 10.2, 9.8, 10, 30]) == pytest.approx(10)


def test_filtered_mean_falls_back_to_median():
    assert Photometer.filtered_mean([1, 5, 9]) == 5


def test_filtered_mean_negative_values():
    assert Photometer.filtered_mean([-5.0, -5.2, -4.8]) == pytest.approx(-5.0)


def test_middle_time_rounds_half_up():
    start = datetime(2026, 1, 1, 0, 0, 0, 500000, tzinfo=timezone.utc)
    assert Photometer.middle_time(start, 41) == datetime(2026, 1, 1, 0, 0, 21, 500000, tzinfo=timezone.utc)


def test_measure(fake_sqm):
    device = SQMLE("127.0.0.1", port=fake_sqm.server_address[1], timeout=2)
    measurement = Photometer(device, measures=2, pause=0).measure()
    assert measurement.msas == pytest.approx(19.29)
    assert measurement.temperature == 27.0
    assert measurement.frequency == 2
    assert measurement.counts == 0
    assert measurement.utc.tzinfo is timezone.utc


class FakeDevice:
    """Device returning predefined readings."""

    def __init__(self, readings: list[Reading]) -> None:
        self.readings = list(readings)

    def read(self) -> Reading:
        return self.readings.pop(0)


def reading(msas: float, fresh: bool = True) -> Reading:
    return Reading(msas=msas, frequency=10, counts=1, period=0.1, temperature=5, fresh=fresh)


def measure(readings: list[Reading]):
    return Photometer(FakeDevice(readings), measures=len(readings), pause=0).measure()


def test_saturated_measurement_is_skipped():
    assert measure([reading(0), reading(0), reading(-1.2)]) is None


def test_saturated_readings_are_ignored():
    assert measure([reading(0), reading(18.0), reading(18.0)]).msas == pytest.approx(18.0)


def test_stale_readings_are_ignored():
    assert measure([reading(21.0), reading(21.0, fresh=False), reading(21.2)]).msas == pytest.approx(21.1, abs=0.01)


def test_all_stale_uses_latest_reading():
    assert measure([reading(21.3, fresh=False), reading(21.4, fresh=False)]).msas == pytest.approx(21.4)
