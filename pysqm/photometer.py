"""Averaged measurements from the photometer."""

import logging
import math
import statistics
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pysqm.device import SQMLE

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Measurement:
    """Average of several readings, timestamped at the middle of the acquisition."""

    utc: datetime
    temperature: float
    counts: float
    frequency: float
    msas: float


class Photometer:
    """
    Take averaged measurements from an SQM-LE.

    Parameters
    ----------
    device : SQMLE
        Connected device.
    measures : int, optional
        Readings averaged in each measurement.
    pause : float, optional
        Seconds between the start of two consecutive readings.
    """

    def __init__(self, device: SQMLE, measures: int = 5, pause: float = 10) -> None:
        self.__device = device
        self.__measures = measures
        self.__pause = pause

    def measure(self) -> Measurement | None:
        """
        Take the configured number of readings and average them, discarding outliers.

        Saturated readings are ignored, and so are stale ones when fresh readings are available: in a very dark sky the
        device can return the same reading several times. If all readings are stale, the most recent one is used.

        Returns
        -------
        Measurement or None
            The measurement, or None if the sensor was saturated (daylight) during all the readings.
        """
        readings = []
        start = datetime.now(timezone.utc)
        for remaining in range(self.__measures - 1, -1, -1):
            reading_start = time.monotonic()
            readings.append(self.__device.read())
            if remaining:
                time.sleep(max(1.0, self.__pause - (time.monotonic() - reading_start)))
        elapsed = int((datetime.now(timezone.utc) - start).total_seconds())

        valid = [reading for reading in readings if not reading.saturated]
        if not valid:
            return None
        used = [reading for reading in valid if reading.fresh] or valid[-1:]
        return Measurement(
            utc=self.middle_time(start, elapsed),
            temperature=self.filtered_mean([reading.temperature for reading in used]),
            counts=self.filtered_mean([reading.counts for reading in used]),
            frequency=self.filtered_mean([reading.frequency for reading in used]),
            msas=-2.5 * math.log10(self.filtered_mean([10 ** (-0.4 * reading.msas) for reading in used])),
        )

    @staticmethod
    def middle_time(start: datetime, elapsed: int) -> datetime:
        """
        Timestamp of a measurement: its start plus half its duration, rounded to whole seconds.

        Parameters
        ----------
        start : datetime
            Time of the first reading.
        elapsed : int
            Whole seconds between the first and the last reading.
        """
        return start + timedelta(seconds=int(elapsed / 2 + 0.5))

    @staticmethod
    def filtered_mean(values: list[float], sigma: float = 3) -> float:
        """
        Mean of the values within the allowed deviation from the median, or the median if none is.

        The allowed deviation is the smaller of 20% of the median and ``sigma`` standard deviations plus 0.1.

        Parameters
        ----------
        values : list of float
            Readings to average.
        sigma : float, optional
            Number of standard deviations allowed.
        """
        median = statistics.median(values)
        max_deviation = min(0.2 * abs(median), sigma * statistics.pstdev(values) + 0.1)
        accepted = [value for value in values if abs(value - median) <= max_deviation]
        if not accepted:
            logger.warning("High dispersion found in the last readings, using the median")
            return median
        return statistics.fmean(accepted)
