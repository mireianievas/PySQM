from dataclasses import replace
from datetime import date, datetime, timezone

import pytest

from pysqm.datafile import DataFile
from pysqm.settings import Settings

EXPECTED_HEADER = """\
# Definition of the community standard for skyglow observations 1.0
# URL: http://www.darksky.org/NSBM/sdf1.0.pdf
# Number of header lines: 35
# This data is released under the following license: ODbL 1.0 http://opendatacommons.org/licenses/odbl/summary/
# Device type: SQM-LE
# Instrument ID: SQM_LE-SCHIAP
# Data supplier: Societa` Astronomica G.V. Schiaparelli
# Location name: Varese/Italy - Osservatorio Schiaparelli
# Position: 45.86889, 8.77083, 1226
# Local timezone: UTC+1
# Time Synchronization: NTP
# Moving / Stationary position: STATIONARY
# Moving / Fixed look direction: FIXED
# Number of channels: 1
# Filters per channel: HOYA CM-500
# Measurement direction per channel: 0., 0.
# Field of view: 20
# Number of fields per line: 6
# SQM serial number: 413
# SQM firmware version: 23
# SQM cover offset value: 0
# SQM readout test ix: i,00000004,00000003,00000023,00000413
# SQM readout test rx: r, 19.29m,0000000002Hz,0000000000c,0000000.000s, 027.0C
# SQM readout test cx: c,00000019.84m,0000151.517s, 022.2C,00000008.71m, 023.2C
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

EXPECTED_RECORD = "2026-12-03T22:15:30.000;2026-12-03T23:15:30.000;12.50;0.000;2.000;19.290\n"


def test_header(settings, metadata):
    header = DataFile(settings, metadata).header()
    assert header == EXPECTED_HEADER
    assert len(header.splitlines()) == 35


@pytest.mark.parametrize("offset, label", [(0, "UTC"), (2, "UTC+2"), (-3, "UTC-3"), (5.5, "UTC+5.5")])
def test_header_timezone(settings, metadata, offset, label):
    header = DataFile(replace(settings, local_timezone=offset), metadata).header()
    assert f"# Local timezone: {label}\n" in header


def test_format_record(settings, metadata, measurement):
    assert DataFile(settings, metadata).format_record(measurement) == EXPECTED_RECORD


@pytest.mark.parametrize(
    "utc, night",
    [
        (datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc), date(2026, 12, 3)),
        (datetime(2026, 12, 4, 10, 59, 59, tzinfo=timezone.utc), date(2026, 12, 3)),
        (datetime(2026, 12, 4, 11, 0, tzinfo=timezone.utc), date(2026, 12, 4)),
    ],
)
def test_night_changes_at_local_noon(settings, metadata, utc, night):
    assert DataFile(settings, metadata).night(utc) == night


def test_paths_month_follows_night(settings, metadata):
    paths = DataFile(settings, metadata).paths(datetime(2026, 4, 1, 3, 0, tzinfo=timezone.utc))
    assert paths.monthly == settings.data_dir / "SQM_SCHIAP_2026-03.dat"
    assert paths.current == settings.data_dir / "SQM_SCHIAP.dat"


def test_write(settings: Settings, metadata, measurement):
    datafile = DataFile(settings, metadata)
    datafile.write(measurement)
    paths = datafile.write(replace(measurement, msas=19.3))
    expected = EXPECTED_HEADER + EXPECTED_RECORD + EXPECTED_RECORD.replace("19.290", "19.300")
    assert paths.monthly.read_bytes() == expected.encode()
    assert paths.current.read_bytes() == expected.encode()
    assert not paths.current.with_name(paths.current.name + ".tmp").exists()
    assert sorted(settings.data_dir.iterdir()) == sorted([paths.current, paths.monthly])


def test_current_starts_again_each_night(settings, metadata, measurement):
    datafile = DataFile(settings, metadata)
    datafile.write(measurement)
    next_night = replace(measurement, utc=datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc))
    paths = datafile.write(next_night)
    assert paths.current.read_text() == EXPECTED_HEADER + datafile.format_record(next_night)
    assert len(paths.monthly.read_text().splitlines()) == 37


def test_restart_in_same_night_appends(settings, metadata, measurement):
    DataFile(settings, metadata).write(measurement)
    paths = DataFile(settings, metadata).write(replace(measurement, msas=19.3))
    assert paths.current.read_text() == EXPECTED_HEADER + EXPECTED_RECORD + EXPECTED_RECORD.replace("19.290", "19.300")


def test_restart_in_new_night_starts_again(settings, metadata, measurement):
    DataFile(settings, metadata).write(measurement)
    datafile = DataFile(settings, metadata)
    next_night = replace(measurement, utc=datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc))
    paths = datafile.write(next_night)
    assert paths.current.read_text() == EXPECTED_HEADER + datafile.format_record(next_night)


def test_current_without_records_starts_again(settings, metadata, measurement):
    datafile = DataFile(settings, metadata)
    datafile.current_path.write_text(EXPECTED_HEADER)
    datafile.write(measurement)
    assert datafile.current_path.read_text() == EXPECTED_HEADER + EXPECTED_RECORD


def test_cut_line_is_completed(settings, metadata, measurement):
    datafile = DataFile(settings, metadata)
    datafile.write(measurement)
    paths = datafile.paths(measurement.utc)
    for path in (paths.monthly, paths.current):
        path.write_bytes(path.read_bytes()[:-10])
    DataFile(settings, metadata).write(measurement)
    for path in (paths.monthly, paths.current):
        assert path.read_text().endswith(EXPECTED_RECORD[:-10] + "\n" + EXPECTED_RECORD)


def test_current_not_utf8_starts_again(settings, metadata, measurement):
    datafile = DataFile(settings, metadata)
    datafile.current_path.write_bytes(b"# Location name: Citt\xe0\n")
    datafile.write(measurement)
    assert datafile.current_path.read_text() == EXPECTED_HEADER + EXPECTED_RECORD
