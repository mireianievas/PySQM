import time

import pytest

from pysqm.device import SQMLE, DeviceError, Reading

from .conftest import CX, IX, RX


def connect(server, retries=3) -> SQMLE:
    device = SQMLE("127.0.0.1", port=server.server_address[1], timeout=2, retries=retries, retry_pause=0)
    device.connect()
    return device


def test_parse_metadata():
    assert SQMLE.parse_metadata(IX) == (4, 3, 23, 413)


def test_parse_reading():
    reading = SQMLE.parse_reading("r, 18.50m,0000000150Hz,0000000020c,0000000.007s, -05.3C")
    assert reading == Reading(msas=18.5, frequency=150, counts=20, period=0.007, temperature=-5.3)


def test_parse_reading_uses_period_at_low_frequency():
    reading = SQMLE.parse_reading("r, 21.50m,0000000003Hz,0000000020c,0000000.400s, 005.0C")
    assert reading.frequency == pytest.approx(2.5)


def test_read_metadata(fake_sqm):
    device = connect(fake_sqm)
    try:
        metadata = device.read_metadata()
    finally:
        device.close()
    assert (metadata.protocol_number, metadata.model_number) == (4, 3)
    assert (metadata.feature_number, metadata.serial_number) == (23, 413)
    assert (metadata.ix_readout, metadata.cx_readout, metadata.rx_readout) == (IX, CX, RX)
    assert fake_sqm.commands == [b"ix", b"cx", b"rx"]


def test_retry_after_garbage(fake_sqm):
    fake_sqm.garbage = 2
    device = connect(fake_sqm)
    try:
        assert device.read().msas == pytest.approx(19.29)
    finally:
        device.close()
    assert len(fake_sqm.commands) == 3


def test_reconnects_silently_after_idle_close(fake_sqm, caplog):
    fake_sqm.close_after_answer = True
    device = connect(fake_sqm)
    try:
        for _ in range(3):
            assert device.read().msas == pytest.approx(19.29)
            time.sleep(0.1)
    finally:
        device.close()
    assert fake_sqm.connections == 3
    assert "failed" not in caplog.text


def test_skips_stale_answer(fake_sqm, caplog):
    fake_sqm.stale = RX.encode() + b",00003290\r\n"
    device = connect(fake_sqm)
    try:
        metadata = device.read_metadata()
    finally:
        device.close()
    assert metadata.ix_readout == IX
    assert fake_sqm.commands == [b"ix", b"cx", b"rx"]
    assert "failed" not in caplog.text


def test_gives_up_after_retries(fake_sqm):
    fake_sqm.garbage = 10
    device = connect(fake_sqm, retries=2)
    try:
        with pytest.raises(DeviceError, match="after 2 attempts"):
            device.read()
    finally:
        device.close()
