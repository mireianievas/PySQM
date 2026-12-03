from datetime import datetime, timezone

import pytest

from pysqm.device import SQMLE
from pysqm.photometer import Photometer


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
    device.connect()
    try:
        measurement = Photometer(device, measures=2, pause=0).measure()
    finally:
        device.close()
    assert measurement.msas == pytest.approx(19.29)
    assert measurement.temperature == 27.0
    assert measurement.frequency == 2
    assert measurement.counts == 0
    assert measurement.utc.tzinfo is timezone.utc


def test_saturated_sensor_is_not_negative_zero(fake_sqm):
    fake_sqm.answers[b"rx"] = "r, 00.00m,0000579292Hz,0000000000c,0000000.000s, 026.1C"
    device = SQMLE("127.0.0.1", port=fake_sqm.server_address[1], timeout=2)
    device.connect()
    try:
        measurement = Photometer(device, measures=1, pause=0).measure()
    finally:
        device.close()
    assert f"{measurement.msas:.3f}" == "0.000"
