"""Shared fixtures: a fake SQM-LE server and sample data."""

import socketserver
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pysqm.device import Metadata
from pysqm.photometer import Measurement
from pysqm.settings import Settings

IX = "i,00000004,00000003,00000023,00000413"
CX = "c,00000019.84m,0000151.517s, 022.2C,00000008.71m, 023.2C"
RX = "r, 19.29m,0000000002Hz,0000000000c,0000000.000s, 027.0C"


class FakeSQMLE(socketserver.ThreadingTCPServer):
    """TCP server answering ``ix``, ``cx`` and ``rx`` like an SQM-LE; ``answers`` can be changed by tests."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.answers = {b"ix": IX, b"cx": CX, b"rx": RX}
        self.garbage = 0
        self.close_after_answer = False
        self.stale = b""
        self.commands: list[bytes] = []
        self.connections = 0


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        server: FakeSQMLE = self.server
        try:
            self.__serve(server)
        except ConnectionResetError:
            pass

    def __serve(self, server: FakeSQMLE) -> None:
        server.connections += 1
        while command := self.request.recv(2):
            server.commands.append(command)
            if server.stale:
                self.request.sendall(server.stale)
                server.stale = b""
            if server.garbage:
                server.garbage -= 1
                self.request.sendall(b"garbage\r\n")
            else:
                self.request.sendall(server.answers[command].encode() + b"\r\n")
            if server.close_after_answer:
                return


@pytest.fixture
def fake_sqm():
    server = FakeSQMLE()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        observatory_name="SCHIAP",
        latitude=45.86889,
        longitude=8.77083,
        altitude=1226,
        location_name="Varese/Italy - Osservatorio Schiaparelli",
        data_supplier="Societa` Astronomica G.V. Schiaparelli",
        local_timezone=1,
        data_dir=tmp_path,
    )


@pytest.fixture
def metadata() -> Metadata:
    return Metadata(4, 3, 23, 413, IX, CX, RX)


@pytest.fixture
def measurement() -> Measurement:
    return Measurement(
        utc=datetime(2026, 12, 3, 22, 15, 30, tzinfo=timezone.utc),
        temperature=12.5,
        counts=0,
        frequency=2,
        msas=19.29,
    )
