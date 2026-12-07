import shutil
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest

from pysqm.datafile import DataFile
from pysqm.summary import HEADER_TEMPLATE, NightlyStatistics, NightSummary, Record, StatisticsFile, sun_altitude

NIGHT_FILE = Path(__file__).parent / "fixtures" / "20261202_120000_SQM-SCHIAP.dat"
HEADER = HEADER_TEMPLATE.replace("$NAME", "SQM_SCHIAP")
# Computed independently with numpy and pyephem: the old PySQM algorithm, with the smoothing residual centred.
EXPECTED_LINE = "2026-12-02;916;37;20.2800;0.0004;37;0.0034;16.1;17.4\n"


@pytest.fixture
def nightly(settings, metadata):
    return NightlyStatistics(settings, DataFile(settings, metadata))


def records_of(night: date) -> list[Record]:
    """Records of the test night file that belong to the given night."""
    local = timezone(timedelta(hours=1))
    return [
        r
        for r in NightlyStatistics.read_records(NIGHT_FILE)
        if (r.utc.astimezone(local) - timedelta(hours=12)).date() == night
    ]


@pytest.mark.parametrize(
    "utc, altitude",
    [
        # Reference values from pyephem, geometric (no refraction).
        (datetime(2026, 12, 2, 22, 0, tzinfo=timezone.utc), -61.7749),
        (datetime(2026, 6, 21, 11, 30, tzinfo=timezone.utc), 67.5583),
        (datetime(2026, 3, 20, 5, 10, tzinfo=timezone.utc), -4.0187),
    ],
)
def test_sun_altitude(utc, altitude):
    assert sun_altitude(utc, 45.86889, 8.77083) == pytest.approx(altitude, abs=0.01)


def test_smooth_keeps_constant_series():
    assert NightSummary.smooth([20.0] * 50, 7) == pytest.approx([20.0] * 50)


def test_smooth_is_centred():
    values = [0.0] * 20 + [1.0] + [0.0] * 20
    smoothed = NightSummary.smooth(values, 7)
    assert max(range(len(values)), key=smoothed.__getitem__) == 20
    assert smoothed[17] == pytest.approx(smoothed[23])


def test_smooth_short_window():
    assert NightSummary.smooth([1.0, 2.0], 1) == [1.0, 2.0]


def test_summary_of_real_night():
    summary = NightSummary.from_records(date(2026, 12, 2), records_of(date(2026, 12, 2)), 45.86889, 8.77083)
    assert summary.format() == EXPECTED_LINE


def test_tiny_error_is_not_in_scientific_notation():
    summary = NightSummary(date(2026, 12, 1), 914, 37, 20.3, 8.9748e-05, 37, 0.0019, 14.8, 16.1)
    assert summary.format() == "2026-12-01;914;37;20.3000;0.0001;37;0.0019;14.8;16.1\n"


def test_whole_night_used_without_astronomical_night(caplog):
    # Ten records at sunset, all with the Sun above -18 degrees.
    start = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
    records = [Record(start + timedelta(minutes=i), 10.0 + i, 15.0 + i / 10) for i in range(10)]
    summary = NightSummary.from_records(date(2026, 12, 2), records, 45.86889, 8.77083)
    assert summary.number == 10
    assert (summary.min_temperature, summary.max_temperature) == (10.0, 19.0)
    assert "using the whole night" in caplog.text


def test_statistics_file_new(tmp_path):
    stats = StatisticsFile(tmp_path / "Statistics_SQM_SCHIAP.dat", "SQM_SCHIAP")
    summary = NightSummary.from_records(date(2026, 12, 2), records_of(date(2026, 12, 2)), 45.86889, 8.77083)
    stats.write(summary)
    assert stats.path.read_text() == HEADER + EXPECTED_LINE
    assert stats.nights() == [date(2026, 12, 2)]


def test_statistics_file_replaces_night(tmp_path):
    path = tmp_path / "Statistics_SQM_SCHIAP.dat"
    old = "2026-12-01;914;37;20.3000;8.9748;37;0.0113;14.8;16.1\n"
    path.write_text(HEADER + old + "2026-12-02;915;37;20.2800;0.0004;37;0.0150;16.1;17.4\n")
    stats = StatisticsFile(path, "SQM_SCHIAP")
    stats.write(NightSummary.from_records(date(2026, 12, 2), records_of(date(2026, 12, 2)), 45.86889, 8.77083))
    assert path.read_text() == HEADER + old + EXPECTED_LINE
    assert not path.with_name(path.name + ".tmp").exists()


def test_statistics_file_adds_missing_header(tmp_path):
    path = tmp_path / "Statistics_SQM_SCHIAP.dat"
    path.write_text("# old header\n2026-12-01;914;37;20.3000;0.0001;37;0.0019;14.8;16.1")
    stats = StatisticsFile(path, "SQM_SCHIAP")
    stats.write(NightSummary(date(2026, 12, 2), 1, 1, 20.0, 0.0, 1, 0.0, 1.0, 2.0))
    assert path.read_text() == (
        HEADER
        + "2026-12-01;914;37;20.3000;0.0001;37;0.0019;14.8;16.1\n2026-12-02;1;1;20.0000;0.0000;1;0.0000;1.0;2.0\n"
    )


def test_catch_up_from_last_night(settings, nightly):
    shutil.copy(NIGHT_FILE, settings.data_dir / "SQM_SCHIAP_2026-12.dat")
    nightly.file.path.write_text(HEADER + "2026-11-30;911;37;20.2200;0.0008;37;0.0201;12.5;14.8\n")
    nightly.catch_up(date(2026, 12, 3))
    # 2026-12-01 and 2026-12-03 have no data in the monthly file; the morning of 2026-12-03 belongs to 2026-12-02.
    assert nightly.file.nights() == [date(2026, 11, 30), date(2026, 12, 2)]
    assert nightly.file.path.read_text().endswith(EXPECTED_LINE)


def test_catch_up_without_file_writes_only_last_night(settings, nightly):
    shutil.copy(NIGHT_FILE, settings.data_dir / "SQM_SCHIAP_2026-12.dat")
    nightly.catch_up(date(2026, 12, 2))
    assert nightly.file.path.read_text() == HEADER + EXPECTED_LINE


def test_catch_up_errors_are_logged(settings, nightly, caplog):
    shutil.copy(NIGHT_FILE, settings.data_dir / "SQM_SCHIAP_2026-12.dat")
    nightly.file.path.with_name(nightly.file.path.name + ".tmp").mkdir()
    nightly.catch_up(date(2026, 12, 2))
    assert "Cannot update the statistics file" in caplog.text
    assert not nightly.file.path.exists()


@pytest.mark.parametrize(
    "utc, until",
    [
        # Sensor saturated at 08:37 local: the night that started on 2026-12-02 is over.
        (datetime(2026, 12, 3, 7, 37, tzinfo=timezone.utc), date(2026, 12, 2)),
        # Saturated in the middle of the night (e.g. a car light): only the previous nights.
        (datetime(2026, 12, 3, 1, 0, tzinfo=timezone.utc), date(2026, 12, 1)),
        # Startup in the afternoon: the previous night is over.
        (datetime(2026, 12, 3, 13, 0, tzinfo=timezone.utc), date(2026, 12, 2)),
    ],
)
def test_at_daylight(nightly, utc, until):
    with mock.patch.object(nightly, "catch_up") as catch_up:
        nightly.at_daylight(utc)
    catch_up.assert_called_once_with(until)


def test_statistics_file_name(settings, metadata):
    nightly = NightlyStatistics(replace(settings, device_shorttype="SQM2"), DataFile(settings, metadata))
    assert nightly.file.path == settings.data_dir / "Statistics_SQM2_SCHIAP.dat"


def test_at_daylight_before_sunrise_waits(nightly):
    # 07:00 local on 2026-12-03: the astronomical night is over but the Sun is not up yet.
    with mock.patch.object(nightly, "catch_up") as catch_up:
        nightly.at_daylight(datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc))
    catch_up.assert_called_once_with(date(2026, 12, 1))


def test_unreadable_data_lines_are_skipped(settings, nightly, caplog):
    monthly = settings.data_dir / "SQM_SCHIAP_2026-12.dat"
    content = NIGHT_FILE.read_text()
    monthly.write_text(content + "2026-12-03T05:00:00.000;2026-12-03T06:00:00.000;10.0\nbroken\n")
    nightly.catch_up(date(2026, 12, 2))
    assert nightly.file.path.read_text() == HEADER + EXPECTED_LINE
    assert "2 unreadable lines skipped" in caplog.text


def test_unreadable_statistics_lines_are_ignored(settings, nightly, caplog):
    shutil.copy(NIGHT_FILE, settings.data_dir / "SQM_SCHIAP_2026-12.dat")
    nightly.file.path.write_text("﻿" + HEADER + "2026-11-30;911;37;20.2200;0.0008;37;0.0201;12.5;14.8\n2026-12-0")
    nightly.catch_up(date(2026, 12, 2))
    assert nightly.file.nights() == [date(2026, 11, 30), date(2026, 12, 2)]
    assert "Unreadable line" in caplog.text
