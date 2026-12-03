"""Communication with a Unihedron SQM-LE photometer over TCP."""

import logging
import socket
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

DEFAULT_PORT = 10001
DISCOVERY_PORT = 30718
ANSWER_PREFIXES = ("i,", "c,", "r,")
# First firmware feature version answering ``r1x``, which tells whether a reading is fresh or stale.
FRESHNESS_FEATURE = 58


class DeviceError(Exception):
    """The photometer did not answer as expected."""


@dataclass(frozen=True)
class Metadata:
    """Identification of the photometer and the raw test readouts written in the file header."""

    protocol_number: int
    model_number: int
    feature_number: int
    serial_number: int
    ix_readout: str
    cx_readout: str
    rx_readout: str


@dataclass(frozen=True)
class Reading:
    """
    A single reading.

    ``fresh`` is false when the device reports (``r1x``) that the reading did not change since the previous request,
    because in a very dark sky the sensor had not gathered enough light yet.
    """

    msas: float
    frequency: float
    counts: float
    period: float
    temperature: float
    fresh: bool = True

    @property
    def saturated(self) -> bool:
        """Whether the sensor reached its upper brightness limit (0.00 mag/arcsec² or less, e.g. in daylight)."""
        return self.msas <= 0


class SQMLE:
    """
    SQM-LE photometer reachable over the network.

    The device serves a single TCP connection at a time and answers each command with one line terminated by
    ``\\r\\n``. As recommended by the manufacturer, every command uses its own short connection, closed as soon as
    the answer is read, so that other programs can access the device between readings. Failed commands are retried.

    Parameters
    ----------
    address : str
        IP address or host name of the device; if empty it is searched on the local network.
    port : int, optional
        TCP port of the device.
    timeout : float, optional
        Socket timeout in seconds.
    retries : int, optional
        Attempts for each command before giving up.
    retry_pause : float, optional
        Seconds to wait between two attempts.
    """

    def __init__(
        self,
        address: str = "",
        port: int = DEFAULT_PORT,
        timeout: float = 20,
        retries: int = 10,
        retry_pause: float = 2,
    ) -> None:
        self.__address = address
        self.__port = port
        self.__timeout = timeout
        self.__retries = retries
        self.__retry_pause = retry_pause
        self.__reading_command = "rx"

    @property
    def address(self) -> str:
        """Address of the device, known after the first command when discovery was used."""
        return self.__address

    def read_metadata(self) -> Metadata:
        """
        Read the identification (``ix``), calibration (``cx``) and a test reading (``rx``).

        Devices with firmware feature 58 or later are then read with ``r1x``, which also reports freshness.
        """
        ix_readout = self.__query("ix", "i,", self.parse_metadata)
        cx_readout = self.__query("cx", "c,", lambda line: None)
        rx_readout = self.__query("rx", "r,", self.parse_reading)
        protocol, model, feature, serial = self.parse_metadata(ix_readout)
        self.__reading_command = "r1x" if feature >= FRESHNESS_FEATURE else "rx"
        logger.info("Sensor info: %s", ix_readout)
        logger.info("Calibration info: %s", cx_readout)
        return Metadata(protocol, model, feature, serial, ix_readout, cx_readout, rx_readout)

    def read(self) -> Reading:
        """Take one reading (``r1x`` if supported, otherwise ``rx``)."""
        line = self.__query(self.__reading_command, "r,", self.parse_reading)
        logger.debug("Data: %s", line)
        return self.parse_reading(line)

    @staticmethod
    def parse_metadata(line: str) -> tuple[int, int, int, int]:
        """
        Parse an ``ix`` answer such as ``i,00000004,00000003,00000023,00000413``.

        Returns
        -------
        tuple of int
            Protocol, model, feature (firmware) and serial numbers.
        """
        fields = line.replace(" ", "").strip().split(",")
        return int(fields[1]), int(fields[2]), int(fields[3]), int(fields[4])

    @staticmethod
    def parse_reading(line: str) -> Reading:
        """
        Parse an ``rx`` or ``r1x`` answer.

        For example ``r, 19.29m,0000000002Hz,0000000000c,0000000.000s, 027.0C``; ``r1x`` appends the unaveraged reading
        and the freshness flag (``F``/``P`` fresh, ``S`` stale): ``..., 027.0C, 19.31m,S``.
        """
        fields = line.replace(" ", "").strip().split(",")
        msas = float(fields[1].removesuffix("m"))
        frequency = float(fields[2].removesuffix("Hz"))
        counts = float(fields[3].removesuffix("c"))
        period = float(fields[4].removesuffix("s"))
        temperature = float(fields[5].removesuffix("C"))
        # At low light the frequency resolution is poor: the period is more accurate.
        if frequency < 30 and period > 0:
            frequency = 1 / period
        fresh = not (len(fields) > 7 and fields[7] == "S")
        return Reading(msas, frequency, counts, period, temperature, fresh)

    @staticmethod
    def discover(timeout: float = 3) -> str:
        """
        Find an SQM-LE on the local network with a UDP broadcast.

        Parameters
        ----------
        timeout : float, optional
            Seconds to wait for answers.

        Returns
        -------
        str
            Address of the first device that answered.
        """
        logger.info("Searching for an SQM-LE on the local network")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(timeout)
            sock.sendto(bytes.fromhex("000000f6"), ("255.255.255.255", DISCOVERY_PORT))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    data, (address, _) = sock.recvfrom(64)
                except TimeoutError:
                    break
                if len(data) >= 30 and data[3] == 0xF7:
                    logger.info("Found SQM-LE at %s (MAC %s)", address, data[24:30].hex(":"))
                    return address
        raise DeviceError("no SQM-LE found on the local network")

    def __query(self, command: str, prefix: str, validate) -> str:
        """Send a command and return its validated answer, retrying on failure."""
        if not self.__address:
            self.__address = self.discover()
        error: Exception | None = None
        for attempt in range(1, self.__retries + 1):
            try:
                line = self.__request(command, prefix)
                if not line.startswith(prefix):
                    raise DeviceError(f"unexpected answer to {command!r}: {line!r}")
                validate(line)
                return line
            except (OSError, ValueError, IndexError, DeviceError) as exc:
                error = exc
                logger.warning("Attempt %d/%d of %r failed: %s", attempt, self.__retries, command, exc)
            if attempt < self.__retries:
                time.sleep(self.__retry_pause)
        raise DeviceError(f"no valid answer to {command!r} after {self.__retries} attempts: {error}")

    def __request(self, command: str, prefix: str) -> str:
        """
        Open a connection, send a command and return its answer line.

        Answers to other commands, left over by a client that was interrupted before reading them, are skipped.
        """
        with socket.create_connection((self.__address, self.__port), timeout=self.__timeout) as sock:
            sock.sendall(command.encode("ascii"))
            buffer = b""
            while True:
                while b"\n" not in buffer:
                    chunk = sock.recv(256)
                    if not chunk:
                        raise DeviceError("connection closed by the device")
                    buffer += chunk
                raw, _, buffer = buffer.partition(b"\n")
                line = raw.decode("ascii", errors="replace").strip()
                if line and (line.startswith(prefix) or line[:2] not in ANSWER_PREFIXES):
                    return line
                logger.debug("Skipping stale answer: %s", line)
