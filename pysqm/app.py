"""Main acquisition loop."""

import logging
import signal
import sys
import time

from pysqm import __version__
from pysqm.datafile import DataFile
from pysqm.device import SQMLE, DeviceError, Metadata
from pysqm.photometer import Photometer
from pysqm.settings import Settings, SettingsError
from pysqm.uploader import FTPSUploader

logger = logging.getLogger("pysqm")

RECONNECT_DELAY = 30


class Application:
    """
    PySQM service: measure continuously, store the data files and upload them if configured.

    Parameters
    ----------
    settings : Settings, optional
        Configuration; by default it is read from the environment when :meth:`run` starts.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.__settings = settings

    def run(self) -> int:
        """
        Run until stopped by SIGINT or SIGTERM.

        Returns
        -------
        int
            Process exit status.
        """
        logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
        try:
            settings = self.__settings or Settings.from_env()
        except SettingsError as exc:
            logger.error("Invalid configuration: %s", exc)
            return 2
        logging.getLogger().setLevel(settings.log_level)
        # SystemExit interrupts sleeps and socket waits, so "docker stop" is immediate.
        signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))

        logger.info("PySQM %s starting for %s", __version__, settings.observatory_name)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.daily_data_dir.mkdir(parents=True, exist_ok=True)

        device = SQMLE(settings.device_addr)
        uploader: FTPSUploader | None = None
        try:
            metadata = self.__connect(device)
            datafile = DataFile(settings, metadata)
            if settings.ftp_enabled:
                uploader = FTPSUploader(settings, datafile)
                uploader.start()
                logger.info(
                    "Uploading %s to %s every %s s",
                    datafile.current_path.name,
                    settings.ftp_host,
                    settings.ftp_interval,
                )
            self.__loop(settings, device, datafile)
        except (KeyboardInterrupt, SystemExit):
            logger.info("Stopping")
        finally:
            if uploader is not None:
                uploader.stop()
            device.close()
        return 0

    @staticmethod
    def __connect(device: SQMLE) -> Metadata:
        """Connect to the device and read its metadata, retrying until it answers."""
        while True:
            try:
                device.connect()
                metadata = device.read_metadata()
                logger.info("Connected to SQM-LE at %s", device.address)
                return metadata
            except (OSError, DeviceError) as exc:
                logger.error("Cannot connect to the photometer: %s; retrying in %d s", exc, RECONNECT_DELAY)
                device.close()
                time.sleep(RECONNECT_DELAY)

    @staticmethod
    def __loop(settings: Settings, device: SQMLE, datafile: DataFile) -> None:
        """Measure and store forever."""
        photometer = Photometer(device, settings.measures_to_average)
        while True:
            start = time.monotonic()
            try:
                measurement = photometer.measure()
            except DeviceError as exc:
                logger.error("Measurement failed: %s; reconnecting in %d s", exc, RECONNECT_DELAY)
                time.sleep(RECONNECT_DELAY)
                try:
                    device.reset()
                except OSError as exc:
                    logger.error("Reconnection failed: %s", exc)
                continue
            datafile.write(measurement)
            logger.info("%s", datafile.format_record(measurement).rstrip())
            time.sleep(max(1.0, settings.delay_between_measures - (time.monotonic() - start)))
