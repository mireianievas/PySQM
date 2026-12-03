import socket

import pytest

from pysqm.device import SQMLE, DeviceError, Reading

from .conftest import CX, IX, RX


def make_device(server, retries=3) -> SQMLE:
    return SQMLE("127.0.0.1", port=server.server_address[1], timeout=2, retries=retries, retry_pause=0)


def test_parse_metadata():
    assert SQMLE.parse_metadata(IX) == (4, 3, 23, 413)


def test_parse_reading():
    reading = SQMLE.parse_reading("r, 18.50m,0000000150Hz,0000000020c,0000000.007s, -05.3C")
    assert reading == Reading(msas=18.5, frequency=150, counts=20, period=0.007, temperature=-5.3)


def test_parse_reading_uses_period_at_low_frequency():
    reading = SQMLE.parse_reading("r, 21.50m,0000000003Hz,0000000020c,0000000.400s, 005.0C")
    assert reading.frequency == pytest.approx(2.5)


def test_parse_r1x_freshness():
    assert SQMLE.parse_reading(RX + ", 19.31m,F").fresh
    assert SQMLE.parse_reading(RX + ", 19.31m,P").fresh
    assert not SQMLE.parse_reading(RX + ", 19.31m,S").fresh
    assert SQMLE.parse_reading(RX + ",00003290").fresh


def test_saturated_reading():
    assert SQMLE.parse_reading("r, 00.00m,0000579292Hz,0000000000c,0000000.000s, 026.1C").saturated
    assert SQMLE.parse_reading("r,-09.42m,0000005915Hz,0000000000c,0000000.000s, 027.0C").saturated
    assert not SQMLE.parse_reading(RX).saturated


@pytest.mark.parametrize("feature, command", [(23, b"rx"), (58, b"r1x"), (75, b"r1x")])
def test_reading_command_depends_on_firmware(fake_sqm, feature, command):
    fake_sqm.answers[b"ix"] = f"i,00000004,00000003,{feature:08d},00000413"
    device = make_device(fake_sqm)
    device.read_metadata()
    device.read()
    assert fake_sqm.commands == [b"ix", b"cx", b"rx", command]


def test_read_metadata(fake_sqm):
    metadata = make_device(fake_sqm).read_metadata()
    assert (metadata.protocol_number, metadata.model_number) == (4, 3)
    assert (metadata.feature_number, metadata.serial_number) == (23, 413)
    assert (metadata.ix_readout, metadata.cx_readout, metadata.rx_readout) == (IX, CX, RX)
    assert fake_sqm.commands == [b"ix", b"cx", b"rx"]


def test_one_connection_per_command(fake_sqm, caplog):
    device = make_device(fake_sqm)
    for _ in range(3):
        assert device.read().msas == pytest.approx(19.29)
    assert fake_sqm.connections == 3
    assert "failed" not in caplog.text


def test_connection_is_released_after_each_command(fake_sqm):
    make_device(fake_sqm).read()
    # The device serves one client at a time: once the answer is read, another program must be able to connect.
    with socket.create_connection(fake_sqm.server_address, timeout=2) as other:
        other.sendall(b"ix")
        assert other.recv(256).startswith(b"i,")


def test_retry_after_garbage(fake_sqm):
    fake_sqm.garbage = 2
    assert make_device(fake_sqm).read().msas == pytest.approx(19.29)
    assert len(fake_sqm.commands) == 3


def test_skips_stale_answer(fake_sqm, caplog):
    fake_sqm.stale = RX.encode() + b",00003290\r\n"
    metadata = make_device(fake_sqm).read_metadata()
    assert metadata.ix_readout == IX
    assert fake_sqm.commands == [b"ix", b"cx", b"rx"]
    assert "failed" not in caplog.text


def test_gives_up_after_retries(fake_sqm):
    fake_sqm.garbage = 10
    with pytest.raises(DeviceError, match="after 2 attempts"):
        make_device(fake_sqm, retries=2).read()


def test_unreachable_device():
    device = SQMLE("127.0.0.1", port=1, timeout=1, retries=2, retry_pause=0)
    with pytest.raises(DeviceError, match="after 2 attempts"):
        device.read()
