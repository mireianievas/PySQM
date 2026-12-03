"""Communication with a Unihedron SQM-LE photometer over TCP."""

import logging
import socket
import struct
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

DEFAULT_PORT = 10001
DISCOVERY_PORT = 30718
ANSWER_PREFIXES = ("i,", "c,", "r,")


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
    """A single ``rx`` reading."""

    msas: float
    frequency: float
    counts: float
    period: float
    temperature: float


class SQMLE:
    """
    SQM-LE photometer reachable over the network.

    The device accepts a single TCP connection and answers each two-letter command with one line terminated by
    ``\\r\\n``. Every command is retried, reopening the connection between attempts.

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
        Seconds to wait before and after reopening the connection on a failed attempt.
    """

    def __init__(
        self,
        address: str = "",
        port: int = DEFAULT_PORT,
        timeout: float = 20,
        retries: int = 10,
        retry_pause: float = 1,
    ) -> None:
        self.__address = address
        self.__port = port
        self.__timeout = timeout
        self.__retries = retries
        self.__retry_pause = retry_pause
        self.__socket: socket.socket | None = None
        self.__buffer = b""

    @property
    def address(self) -> str:
        """Address of the device, known after :meth:`connect` when discovery was used."""
        return self.__address

    def connect(self) -> None:
        """Open the connection, discovering the device first if no address was given."""
        if not self.__address:
            self.__address = self.discover()
        logger.debug("Connecting to SQM-LE at %s:%d", self.__address, self.__port)
        self.__socket = socket.create_connection((self.__address, self.__port), timeout=self.__timeout)
        # Reset the connection on close instead of lingering: the device only accepts one client at a time.
        self.__socket.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.__buffer = b""

    def close(self) -> None:
        """Close the connection, if open."""
        if self.__socket is not None:
            try:
                self.__socket.close()
            finally:
                self.__socket = None

    def reset(self) -> None:
        """Reopen the connection."""
        self.close()
        time.sleep(0.1)
        self.connect()

    def read_metadata(self) -> Metadata:
        """Read the identification (``ix``), calibration (``cx``) and a test reading (``rx``)."""
        ix_readout = self.__query("ix", "i,", self.parse_metadata)
        cx_readout = self.__query("cx", "c,", lambda line: None)
        rx_readout = self.__query("rx", "r,", self.parse_reading)
        protocol, model, feature, serial = self.parse_metadata(ix_readout)
        logger.info("Sensor info: %s", ix_readout)
        logger.info("Calibration info: %s", cx_readout)
        return Metadata(protocol, model, feature, serial, ix_readout, cx_readout, rx_readout)

    def read(self) -> Reading:
        """Take one reading (``rx``)."""
        line = self.__query("rx", "r,", self.parse_reading)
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
        """Parse an ``rx`` answer such as ``r, 19.29m,0000000002Hz,0000000000c,0000000.000s, 027.0C``."""
        fields = line.replace(" ", "").strip().split(",")
        msas = float(fields[1].removesuffix("m"))
        frequency = float(fields[2].removesuffix("Hz"))
        counts = float(fields[3].removesuffix("c"))
        period = float(fields[4].removesuffix("s"))
        temperature = float(fields[5].removesuffix("C"))
        # At low light the frequency resolution is poor: the period is more accurate.
        if frequency < 30 and period > 0:
            frequency = 1 / period
        return Reading(msas, frequency, counts, period, temperature)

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
        error: Exception | None = None
        for attempt in range(1, self.__retries + 1):
            try:
                line = self.__exchange(command, prefix)
                if not line.startswith(prefix):
                    raise DeviceError(f"unexpected answer to {command!r}: {line!r}")
                validate(line)
                return line
            except (OSError, ValueError, IndexError, DeviceError) as exc:
                error = exc
                logger.warning("Attempt %d/%d of %r failed: %s", attempt, self.__retries, command, exc)
            if attempt < self.__retries:
                time.sleep(self.__retry_pause)
                try:
                    self.reset()
                except OSError as exc:
                    logger.warning("Reconnection failed: %s", exc)
                time.sleep(self.__retry_pause)
        raise DeviceError(f"no valid answer to {command!r} after {self.__retries} attempts: {error}")

    def __exchange(self, command: str, prefix: str) -> str:
        """
        Discard stale input, send a command and read its answer line.

        Answers to other commands, left over from a previous connection, are skipped.
        """
        if self.__socket is None:
            raise DeviceError("not connected")
        if not self.__drain():
            # The device drops connections left idle for a few seconds, e.g. during the pause between readings.
            logger.debug("Connection closed by the device while idle, reconnecting")
            self.reset()
        self.__socket.sendall(command.encode("ascii"))
        while True:
            line = self.__read_line()
            if line and (line.startswith(prefix) or line[:2] not in ANSWER_PREFIXES):
                return line
            logger.debug("Skipping stale answer: %s", line)

    def __read_line(self) -> str:
        """Read one line from the device."""
        while b"\n" not in self.__buffer:
            chunk = self.__socket.recv(256)
            if not chunk:
                raise DeviceError("connection closed by the device")
            self.__buffer += chunk
        line, _, self.__buffer = self.__buffer.partition(b"\n")
        return line.decode("ascii", errors="replace").strip()

    def __drain(self) -> bool:
        """
        Drop any unread data, such as late answers to a previous command.

        Returns
        -------
        bool
            Whether the connection is still open.
        """
        self.__buffer = b""
        self.__socket.setblocking(False)
        try:
            while self.__socket.recv(256):
                pass
            return False
        except (BlockingIOError, InterruptedError):
            return True
        except OSError:
            return False
        finally:
            self.__socket.settimeout(self.__timeout)
