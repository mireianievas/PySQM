"""Data files in the community standard for skyglow observations (NSBM ``.dat`` format)."""

import os
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pysqm.device import Metadata
from pysqm.photometer import Measurement
from pysqm.settings import Settings

HEADER_TEMPLATE = """\
# Definition of the community standard for skyglow observations 1.0
# URL: http://www.darksky.org/NSBM/sdf1.0.pdf
# Number of header lines: 35
# This data is released under the following license: ODbL 1.0 http://opendatacommons.org/licenses/odbl/summary/
# Device type: $DEVICE_TYPE
# Instrument ID: $DEVICE_ID
# Data supplier: $DATA_SUPPLIER
# Location name: $LOCATION_NAME
# Position: $OBSLAT, $OBSLON, $OBSALT
# Local timezone: $TIMEZONE
# Time Synchronization: NTP
# Moving / Stationary position: STATIONARY
# Moving / Fixed look direction: FIXED
# Number of channels: 1
# Filters per channel: HOYA CM-500
# Measurement direction per channel: 0., 0.
# Field of view: 20
# Number of fields per line: 6
# SQM serial number: $SERIAL_NUMBER
# SQM firmware version: $FEATURE_NUMBER
# SQM cover offset value: $OFFSET
# SQM readout test ix: $IXREADOUT
# SQM readout test rx: $RXREADOUT
# SQM readout test cx: $CXREADOUT
# Comment:
# Comment:
# Comment:
# Comment:
# Comment: Capture program: PySQM
# blank line 30
# blank line 31
# blank line 32
# UTC Date & Time, Local Date & Time, Temperature, Counts, Frequency, MSAS
# YYYY-MM-DDTHH:mm:ss.fff;YYYY-MM-DDTHH:mm:ss.fff;Celsius;number;Hz;mag/arcsec^2
# END OF HEADER
"""

DEVICE_TYPE = "SQM-LE"


@dataclass(frozen=True)
class DataPaths:
    """Files written for a measurement."""

    monthly: Path
    daily: Path
    current: Path


class DataFile:
    """
    Writer of the monthly, daily and current data files.

    Each measurement is appended to the monthly and the daily (night) file, which get the standard header when
    created; the current file is then replaced with a copy of the daily file. A night runs from local noon to local
    noon, local time being UTC plus a fixed offset with no daylight saving.

    Parameters
    ----------
    settings : Settings
        Site, device and path configuration.
    metadata : Metadata
        Identification of the connected photometer.
    """

    def __init__(self, settings: Settings, metadata: Metadata) -> None:
        self.__settings = settings
        self.__metadata = metadata
        self.__local_tz = timezone(timedelta(hours=settings.local_timezone))
        self.lock = threading.Lock()

    @property
    def current_path(self) -> Path:
        """File holding a copy of the data of the current night."""
        settings = self.__settings
        return settings.data_dir / f"{settings.device_shorttype}_{settings.observatory_name}.dat"

    def header(self) -> str:
        """Standard file header."""
        settings, metadata = self.__settings, self.__metadata
        values = {
            "$DEVICE_TYPE": DEVICE_TYPE,
            "$DEVICE_ID": settings.device_id,
            "$DATA_SUPPLIER": settings.data_supplier,
            "$LOCATION_NAME": settings.location_name,
            "$OBSLAT": str(settings.latitude),
            "$OBSLON": str(settings.longitude),
            "$OBSALT": str(settings.altitude),
            "$TIMEZONE": self.__timezone_label(settings.local_timezone),
            "$SERIAL_NUMBER": str(metadata.serial_number),
            "$FEATURE_NUMBER": str(metadata.feature_number),
            "$OFFSET": str(settings.offset_calibration),
            "$IXREADOUT": metadata.ix_readout,
            "$RXREADOUT": metadata.rx_readout,
            "$CXREADOUT": metadata.cx_readout,
        }
        header = HEADER_TEMPLATE
        for placeholder, value in values.items():
            header = header.replace(placeholder, value)
        return header

    def format_record(self, measurement: Measurement) -> str:
        """Data line of a measurement."""
        utc = measurement.utc.astimezone(timezone.utc)
        local = utc.astimezone(self.__local_tz)
        return (
            f"{utc:%Y-%m-%dT%H:%M:%S}.000;{local:%Y-%m-%dT%H:%M:%S}.000;"
            f"{measurement.temperature:.2f};{measurement.counts:.3f};"
            f"{measurement.frequency:.3f};{measurement.msas:.3f}\n"
        )

    def paths(self, utc: datetime) -> DataPaths:
        """
        Files a measurement taken at the given time belongs to.

        Parameters
        ----------
        utc : datetime
            Timezone-aware time of the measurement.
        """
        settings = self.__settings
        night = (utc.astimezone(self.__local_tz) - timedelta(hours=12)).date()
        name = settings.observatory_name
        short = settings.device_shorttype
        return DataPaths(
            monthly=settings.data_dir / f"{short}_{name}_{night:%Y-%m}.dat",
            daily=settings.daily_data_dir / f"{night:%Y%m%d}_120000_{short}-{name}.dat",
            current=self.current_path,
        )

    def write(self, measurement: Measurement) -> DataPaths:
        """
        Store a measurement in all the data files.

        Parameters
        ----------
        measurement : Measurement
            Measurement to store.

        Returns
        -------
        DataPaths
            Files that were written.
        """
        paths = self.paths(measurement.utc)
        record = self.format_record(measurement)
        with self.lock:
            for path in (paths.monthly, paths.daily):
                self.__append(path, record)
            temporary = paths.current.with_name(paths.current.name + ".tmp")
            temporary.write_bytes(paths.daily.read_bytes())
            os.replace(temporary, paths.current)
        return paths

    def __append(self, path: Path, record: str) -> None:
        """Append a record, writing the header first if the file is new or empty."""
        with path.open("a", encoding="utf-8", newline="\n") as file:
            if file.tell() == 0:
                file.write(self.header())
            file.write(record)

    @staticmethod
    def __timezone_label(offset: int | float) -> str:
        """Header label of a fixed UTC offset, e.g. ``UTC``, ``UTC+1`` or ``UTC-3``."""
        if offset == 0:
            return "UTC"
        return f"UTC+{offset}" if offset > 0 else f"UTC{offset}"
