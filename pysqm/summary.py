"""Summary statistics of each night, kept in the statistics file."""

import logging
import math
import os
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pysqm.datafile import DataFile
from pysqm.settings import Settings

logger = logging.getLogger(__name__)

ASTRONOMICAL_TWILIGHT = -18.0
SUNRISE = 0.0
MIN_NIGHT_RECORDS = 10

HEADER_TEMPLATE = """\
# Summary statistics for $NAME
# Description of columns (CSV file):
# Col 1: Date
# Col 2: Total measures
# Col 3: Number of Best NSB measures
# Col 4: Median of best N NSBs (mag/arcsec2)
# Col 5: Err in the median of best N NSBs (mag/arcsec2)
# Col 6: Window size for the smoothing function
# Col 7: Mean of Abs diff of NSBs data - fourier model (mag/arcsec2)
# Col 8: Min Temp (C) between astronomical twilights
# Col 9: Max Temp (C) between astronomical twilights

"""


def sun_altitude(utc: datetime, latitude: float, longitude: float) -> float:
    """
    Geometric altitude of the Sun's centre in degrees, without refraction.

    Low-precision solar coordinates from the Astronomical Almanac (as in the NOAA solar calculator), accurate to about
    0.01 degrees.

    Parameters
    ----------
    utc : datetime
        Timezone-aware time.
    latitude : float
        Latitude in degrees, north positive.
    longitude : float
        Longitude in degrees, east positive.
    """
    days = utc.timestamp() / 86400 + 2440587.5 - 2451545.0
    centuries = days / 36525
    mean_longitude = 280.46646 + centuries * (36000.76983 + 0.0003032 * centuries)
    anomaly = math.radians(357.52911 + centuries * (35999.05029 - 0.0001537 * centuries))
    centre = (
        math.sin(anomaly) * (1.914602 - centuries * (0.004817 + 0.000014 * centuries))
        + math.sin(2 * anomaly) * (0.019993 - 0.000101 * centuries)
        + math.sin(3 * anomaly) * 0.000289
    )
    node = math.radians(125.04 - 1934.136 * centuries)
    apparent_longitude = math.radians(mean_longitude + centre - 0.00569 - 0.00478 * math.sin(node))
    obliquity = math.radians(
        23
        + (26 + (21.448 - centuries * (46.815 + centuries * (0.00059 - centuries * 0.001813))) / 60) / 60
        + 0.00256 * math.cos(node)
    )
    declination = math.asin(math.sin(obliquity) * math.sin(apparent_longitude))
    right_ascension = math.atan2(math.cos(obliquity) * math.sin(apparent_longitude), math.cos(apparent_longitude))
    sidereal_time = 280.46061837 + 360.98564736629 * days + 0.000387933 * centuries**2
    hour_angle = math.radians(sidereal_time + longitude) - right_ascension
    lat = math.radians(latitude)
    return math.degrees(
        math.asin(math.sin(lat) * math.sin(declination) + math.cos(lat) * math.cos(declination) * math.cos(hour_angle))
    )


@dataclass(frozen=True)
class Record:
    """Values of a data line used by the statistics."""

    utc: datetime
    temperature: float
    msas: float


@dataclass(frozen=True)
class NightSummary:
    """Statistics of one night, as a line of the statistics file."""

    night: date
    number: int
    bests_number: int
    bests_median: float
    bests_error: float
    window: int
    residual: float
    min_temperature: float
    max_temperature: float

    @classmethod
    def from_records(cls, night: date, records: list[Record], latitude: float, longitude: float) -> "NightSummary":
        """
        Summarise the records of a night.

        Only the records taken with the Sun below the astronomical twilight are used, unless there are too few of them:
        then the whole night is. The best measurements are the darkest 1/25 of them. The residual is the mean absolute
        difference between the data and the data smoothed with a Hanning window as long as the best measurements.

        Parameters
        ----------
        night : date
            Date of the noon that starts the night.
        records : list of Record
            Records of the night, in time order; must not be empty.
        latitude, longitude : float
            Site, in degrees.
        """
        dark = [r for r in records if sun_altitude(r.utc, latitude, longitude) < ASTRONOMICAL_TWILIGHT]
        if len(dark) <= MIN_NIGHT_RECORDS:
            logger.warning("Night %s: %d records in astronomical night, using the whole night", night, len(dark))
            dark = records
        msas = [r.msas for r in dark]
        temperatures = [r.temperature for r in dark]
        number = len(msas)
        bests_number = 1 + number // 25
        bests = sorted(msas, reverse=True)[:bests_number]
        return cls(
            night=night,
            number=number,
            bests_number=bests_number,
            bests_median=statistics.median(bests),
            bests_error=statistics.pstdev(bests) / math.sqrt(bests_number),
            window=bests_number,
            residual=statistics.fmean(abs(x - s) for x, s in zip(msas, cls.smooth(msas, bests_number))),
            min_temperature=min(temperatures),
            max_temperature=max(temperatures),
        )

    @staticmethod
    def smooth(values: list[float], window: int) -> list[float]:
        """
        Values smoothed with a centred Hanning window; the ends are padded by reflection.

        Parameters
        ----------
        values : list of float
            Series to smooth; at least ``window`` long.
        window : int
            Window length in samples; below 3 the series is returned unchanged.
        """
        if window < 3:
            return list(values)
        weights = [0.5 - 0.5 * math.cos(2 * math.pi * k / (window - 1)) for k in range(window)]
        total = sum(weights)
        padded = values[window - 1 : 0 : -1] + values + values[-2 : -window - 1 : -1]
        # Shift by half a window so that each value is compared with the smoothed value centred on it.
        start = (window - 1) // 2
        return [
            sum(w * x for w, x in zip(weights, padded[k + start : k + start + window])) / total
            for k in range(len(values))
        ]

    def format(self) -> str:
        """Line of the statistics file."""
        return (
            f"{self.night.isoformat()};{self.number};{self.bests_number};{self.bests_median:.4f};"
            f"{self.bests_error:.4f};{self.window};{self.residual:.4f};"
            f"{self.min_temperature:.1f};{self.max_temperature:.1f}\n"
        )


class StatisticsFile:
    """
    Statistics file, with one line per night.

    Parameters
    ----------
    path : Path
        File location.
    name : str
        Device and observatory name written in the header (e.g. ``SQM_SCHIAP``).
    """

    def __init__(self, path: Path, name: str) -> None:
        self.path = path
        self.__header = HEADER_TEMPLATE.replace("$NAME", name)

    def nights(self) -> list[date]:
        """Nights in the file, in file order; unreadable lines are ignored."""
        nights = []
        for line in self.__lines():
            try:
                nights.append(date.fromisoformat(line.split(";", 1)[0].strip()))
            except ValueError:
                logger.warning("Unreadable line in %s: %r", self.path.name, line.rstrip())
        return nights

    def write(self, summary: NightSummary) -> None:
        """
        Add the line of a night, replacing the previous line of the same night if any.

        Parameters
        ----------
        summary : NightSummary
            Statistics to write.
        """
        prefix = f"{summary.night.isoformat()};"
        lines = [line for line in self.__lines() if not line.startswith(prefix)]
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(self.__header + "".join(lines) + summary.format(), encoding="utf-8", newline="\n")
        os.replace(temporary, self.path)

    def __lines(self) -> list[str]:
        """Data lines of the file, with their line end."""
        try:
            content = self.path.read_text(encoding="utf-8-sig", errors="replace")
        except FileNotFoundError:
            return []
        lines = [line if line.endswith("\n") else line + "\n" for line in content.splitlines()]
        return [line for line in lines if line.strip() and not line.startswith("#")]


class NightlyStatistics:
    """
    Compute the statistics of finished nights from the monthly data files and store them.

    Parameters
    ----------
    settings : Settings
        Site and path configuration.
    datafile : DataFile
        Writer of the data files, which knows the nights and the monthly file names.
    """

    def __init__(self, settings: Settings, datafile: DataFile) -> None:
        self.__settings = settings
        self.__datafile = datafile
        name = f"{settings.device_shorttype}_{settings.observatory_name}"
        self.file = StatisticsFile(settings.data_dir / f"Statistics_{name}.dat", name)

    def at_daylight(self, utc: datetime) -> None:
        """
        Write the statistics of the nights that are over when the sensor saturates at the given time.

        The current night counts as over in the morning before local noon, with the Sun above the horizon: a brief
        saturation earlier (e.g. a car light) must not close a night that is still going on. If the Sun is not yet up,
        the night is written at the next saturation or the next morning.

        Parameters
        ----------
        utc : datetime
            Timezone-aware time.
        """
        settings, night = self.__settings, self.__datafile.night(utc)
        morning = self.__datafile.local_time(utc).hour < 12
        if morning and sun_altitude(utc, settings.latitude, settings.longitude) > SUNRISE:
            self.catch_up(night)
        else:
            self.catch_up(night - timedelta(days=1))

    def catch_up(self, until: date) -> None:
        """
        Write the statistics of every night after the last one in the file, up to the given night.

        If the file has no nights yet, only the given night is written. Errors are logged and never raised, so that the
        acquisition goes on.

        Parameters
        ----------
        until : date
            Last night to write.
        """
        try:
            nights = self.file.nights()
            night = max(nights) + timedelta(days=1) if nights else until
            records_by_month: dict[Path, list[Record]] = {}
            while night <= until:
                self.__write_night(night, records_by_month)
                night += timedelta(days=1)
        except Exception:  # A broken statistics file or data line must not stop the measurements.
            logger.exception("Cannot update the statistics file %s", self.file.path)

    def __write_night(self, night: date, records_by_month: dict[Path, list[Record]]) -> None:
        """Compute and store the statistics of a night, if it has any data."""
        path = self.__datafile.monthly_path(night)
        if path not in records_by_month:
            records_by_month[path] = self.read_records(path)
        records = [r for r in records_by_month[path] if self.__datafile.night(r.utc) == night]
        if not records:
            logger.info("No data for the night of %s: no statistics", night)
            return
        settings = self.__settings
        summary = NightSummary.from_records(night, records, settings.latitude, settings.longitude)
        self.file.write(summary)
        logger.info("Statistics of the night of %s: %s", night, summary.format().rstrip())

    @staticmethod
    def read_records(path: Path) -> list[Record]:
        """
        Records of a data file, or none if it does not exist; unreadable lines are skipped with a warning.

        Parameters
        ----------
        path : Path
            Data file in the NSBM format.
        """
        try:
            with path.open(encoding="utf-8", errors="replace") as file:
                lines = [line for line in file if line.strip() and not line.startswith("#")]
        except FileNotFoundError:
            return []
        records = []
        bad = 0
        for line in lines:
            fields = line.split(";")
            try:
                records.append(
                    Record(
                        utc=datetime.fromisoformat(fields[0]).replace(tzinfo=timezone.utc),
                        temperature=float(fields[2]),
                        msas=float(fields[5]),
                    )
                )
            except (ValueError, IndexError):
                bad += 1
        if bad:
            logger.warning("%d unreadable lines skipped in %s", bad, path.name)
        return records
