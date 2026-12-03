from pathlib import Path

import pytest

from pysqm.settings import Settings, SettingsError

REQUIRED = {
    "PYSQM_OBSERVATORY_NAME": "SCHIAP",
    "PYSQM_LATITUDE": "45.86889",
    "PYSQM_LONGITUDE": "8.77083",
    "PYSQM_ALTITUDE": "1226",
}


def test_defaults():
    settings = Settings.from_env(REQUIRED)
    assert settings.latitude == 45.86889
    assert settings.altitude == 1226 and isinstance(settings.altitude, int)
    assert settings.device_id == "SQM_LE-SCHIAP"
    assert settings.device_shorttype == "SQM"
    assert settings.measures_to_average == 5
    assert settings.local_timezone == 0
    assert settings.data_dir == Path("/app/data")
    assert settings.daily_data_dir == Path("/app/data/datos_diarios")
    assert not settings.ftp_enabled


def test_all_values():
    env = REQUIRED | {
        "PYSQM_DEVICE_ADDR": "192.168.40.35",
        "PYSQM_DEVICE_ID": "my-sqm",
        "PYSQM_LOCAL_TIMEZONE": "5.5",
        "PYSQM_OFFSET_CALIBRATION": "-0.11",
        "PYSQM_DATA_DIR": "/data",
        "PYSQM_DAILY_DATA_DIR": "/daily",
        "PYSQM_LOG_LEVEL": "debug",
        "PYSQM_FTP_HOST": "ftp.example.com",
        "PYSQM_FTP_PORT": "2121",
        "PYSQM_FTP_INTERVAL": "300",
    }
    settings = Settings.from_env(env)
    assert settings.device_addr == "192.168.40.35"
    assert settings.device_id == "my-sqm"
    assert settings.local_timezone == 5.5
    assert settings.offset_calibration == -0.11
    assert settings.daily_data_dir == Path("/daily")
    assert settings.log_level == "DEBUG"
    assert settings.ftp_enabled and settings.ftp_port == 2121 and settings.ftp_interval == 300


@pytest.mark.parametrize("name", list(REQUIRED))
def test_missing_required(name):
    env = dict(REQUIRED)
    env[name] = ""
    with pytest.raises(SettingsError, match=name):
        Settings.from_env(env)


@pytest.mark.parametrize(
    "name, value",
    [
        ("PYSQM_LATITUDE", "north"),
        ("PYSQM_LATITUDE", "91"),
        ("PYSQM_MEASURES_TO_AVERAGE", "0"),
        ("PYSQM_MEASURES_TO_AVERAGE", "2.5"),
        ("PYSQM_LOCAL_TIMEZONE", "25"),
        ("PYSQM_FTP_INTERVAL", "0"),
    ],
)
def test_invalid_values(name, value):
    with pytest.raises(SettingsError, match=name):
        Settings.from_env(REQUIRED | {name: value})
