"""Main acquisition loop."""

import logging
import signal
import sys
import time
from datetime import datetime, timedelta, timezone

from pysqm import __version__
from pysqm.datafile import DataFile
from pysqm.device import SQMLE, DeviceError, Metadata
from pysqm.photometer import Photometer
from pysqm.settings import Settings, SettingsError
from pysqm.summary import NightlyStatistics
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

        device = SQMLE(settings.device_addr)
        uploader: FTPSUploader | None = None
        try:
            metadata = self.__read_metadata(device)
            datafile = DataFile(settings, metadata)
            nightly = NightlyStatistics(settings, datafile)
            nightly.catch_up(datafile.night(datetime.now(timezone.utc)) - timedelta(days=1))
            if settings.ftp_enabled:
                uploader = FTPSUploader(settings, datafile)
                uploader.start()
                logger.info(
                    "Uploading %s to %s every %s s",
                    datafile.current_path.name,
                    settings.ftp_host,
                    settings.ftp_interval,
                )
            self.__loop(settings, device, datafile, nightly)
        except (KeyboardInterrupt, SystemExit):
            logger.info("Stopping")
        finally:
            if uploader is not None:
                uploader.stop()
        return 0

    @staticmethod
    def __read_metadata(device: SQMLE) -> Metadata:
        """Read the device metadata, retrying until it answers."""
        while True:
            try:
                metadata = device.read_metadata()
                logger.info("Connected to SQM-LE at %s", device.address)
                return metadata
            except DeviceError as exc:
                logger.error("Cannot read the photometer: %s; retrying in %d s", exc, RECONNECT_DELAY)
                time.sleep(RECONNECT_DELAY)

    @staticmethod
    def __loop(settings: Settings, device: SQMLE, datafile: DataFile, nightly: NightlyStatistics) -> None:
        """Measure and store forever; update the statistics when the sensor saturates at dawn."""
        photometer = Photometer(device, settings.measures_to_average)
        saturated = False
        while True:
            start = time.monotonic()
            try:
                measurement = photometer.measure()
            except DeviceError as exc:
                logger.error("Measurement failed: %s; retrying in %d s", exc, RECONNECT_DELAY)
                time.sleep(RECONNECT_DELAY)
                continue
            if measurement is None:
                if not saturated:
                    logger.info("Sensor saturated (daylight): no records until it gets darker")
                    nightly.at_daylight(datetime.now(timezone.utc))
                saturated = True
            else:
                if saturated:
                    logger.info("Sensor no longer saturated: recording resumed")
                saturated = False
                try:
                    datafile.write(measurement)
                except OSError as exc:
                    logger.error("Cannot store the measurement: %s", exc)
                else:
                    logger.info("%s", datafile.format_record(measurement).rstrip())
            time.sleep(max(1.0, settings.delay_between_measures - (time.monotonic() - start)))
