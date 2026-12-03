"""Configuration of PySQM, read from ``PYSQM_*`` environment variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

PREFIX = "PYSQM_"


class SettingsError(ValueError):
    """Invalid or missing configuration value."""


@dataclass(frozen=True)
class Settings:
    """
    Runtime configuration.

    Numeric site values keep the type given by the user (``1226`` stays an integer, ``45.86`` a float), because they are
    written verbatim in the file header.
    """

    observatory_name: str
    latitude: int | float
    longitude: int | float
    altitude: int | float
    device_addr: str = ""
    device_shorttype: str = "SQM"
    device_id: str = ""
    location_name: str = ""
    data_supplier: str = ""
    measures_to_average: int = 5
    delay_between_measures: float = 10
    local_timezone: int | float = 0
    offset_calibration: int | float = 0
    data_dir: Path = Path("/app/data")
    daily_data_dir: Path | None = None
    log_level: str = "INFO"
    ftp_host: str = ""
    ftp_port: int = 21
    ftp_user: str = ""
    ftp_password: str = ""
    ftp_remote_dir: str = ""
    ftp_interval: float = 600

    def __post_init__(self) -> None:
        if not self.observatory_name:
            raise SettingsError(f"{PREFIX}OBSERVATORY_NAME must not be empty")
        if not self.device_shorttype:
            raise SettingsError(f"{PREFIX}DEVICE_SHORTTYPE must not be empty")
        if not -90 <= self.latitude <= 90:
            raise SettingsError(f"{PREFIX}LATITUDE must be between -90 and 90")
        if not -180 <= self.longitude <= 180:
            raise SettingsError(f"{PREFIX}LONGITUDE must be between -180 and 180")
        if self.measures_to_average < 1:
            raise SettingsError(f"{PREFIX}MEASURES_TO_AVERAGE must be at least 1")
        if self.delay_between_measures < 0:
            raise SettingsError(f"{PREFIX}DELAY_BETWEEN_MEASURES must not be negative")
        if not -24 < self.local_timezone < 24:
            raise SettingsError(f"{PREFIX}LOCAL_TIMEZONE must be between -24 and 24 hours")
        if self.ftp_interval <= 0:
            raise SettingsError(f"{PREFIX}FTP_INTERVAL must be positive")
        if not self.device_id:
            object.__setattr__(self, "device_id", f"SQM_LE-{self.observatory_name}")
        if self.daily_data_dir is None:
            object.__setattr__(self, "daily_data_dir", self.data_dir / "datos_diarios")

    @property
    def ftp_enabled(self) -> bool:
        """Whether the periodic FTPS upload is configured."""
        return bool(self.ftp_host)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        """
        Build the settings from environment variables.

        Parameters
        ----------
        env : Mapping[str, str], optional
            Variables to read, by default ``os.environ``.
        """
        reader = _EnvReader(os.environ if env is None else env)
        daily_data_dir = reader.string("DAILY_DATA_DIR")
        return cls(
            observatory_name=reader.string("OBSERVATORY_NAME", required=True),
            latitude=reader.number("LATITUDE", required=True),
            longitude=reader.number("LONGITUDE", required=True),
            altitude=reader.number("ALTITUDE", required=True),
            device_addr=reader.string("DEVICE_ADDR"),
            device_shorttype=reader.string("DEVICE_SHORTTYPE", "SQM"),
            device_id=reader.string("DEVICE_ID"),
            location_name=reader.string("LOCATION_NAME"),
            data_supplier=reader.string("DATA_SUPPLIER"),
            measures_to_average=reader.integer("MEASURES_TO_AVERAGE", 5),
            delay_between_measures=reader.number("DELAY_BETWEEN_MEASURES", 10),
            local_timezone=reader.number("LOCAL_TIMEZONE", 0),
            offset_calibration=reader.number("OFFSET_CALIBRATION", 0),
            data_dir=Path(reader.string("DATA_DIR", "/app/data")),
            daily_data_dir=Path(daily_data_dir) if daily_data_dir else None,
            log_level=reader.string("LOG_LEVEL", "INFO").upper(),
            ftp_host=reader.string("FTP_HOST"),
            ftp_port=reader.integer("FTP_PORT", 21),
            ftp_user=reader.string("FTP_USER"),
            ftp_password=reader.string("FTP_PASSWORD"),
            ftp_remote_dir=reader.string("FTP_REMOTE_DIR"),
            ftp_interval=reader.number("FTP_INTERVAL", 600),
        )


class _EnvReader:
    """Typed access to ``PYSQM_*`` variables; empty values count as unset."""

    def __init__(self, env: Mapping[str, str]) -> None:
        self.__env = env

    def string(self, name: str, default: str = "", required: bool = False) -> str:
        """
        Read a string variable.

        Parameters
        ----------
        name : str
            Variable name without the ``PYSQM_`` prefix.
        default : str, optional
            Value used when the variable is unset or empty.
        required : bool, optional
            Raise if the variable is unset or empty.
        """
        value = self.__env.get(PREFIX + name, "").strip()
        if not value:
            if required:
                raise SettingsError(f"{PREFIX}{name} is required")
            return default
        return value

    def number(self, name: str, default: int | float = 0, required: bool = False) -> int | float:
        """Read a number, as an integer when written without decimals, otherwise as a float."""
        value = self.string(name, required=required)
        if not value:
            return default
        try:
            return int(value)
        except ValueError:
            pass
        try:
            return float(value)
        except ValueError:
            raise SettingsError(f"{PREFIX}{name} must be a number, got {value!r}") from None

    def integer(self, name: str, default: int) -> int:
        """Read an integer variable."""
        value = self.string(name)
        if not value:
            return default
        try:
            return int(value)
        except ValueError:
            raise SettingsError(f"{PREFIX}{name} must be an integer, got {value!r}") from None
