"""Periodic upload of the current data file to an FTP server over TLS (FTPS)."""

import ftplib
import io
import logging
import ssl
import threading

from pysqm.datafile import DataFile
from pysqm.settings import Settings

logger = logging.getLogger(__name__)


class FTPSUploader(threading.Thread):
    """
    Background thread that uploads the current data file at a fixed interval.

    It uses explicit FTPS (``AUTH TLS``) with certificate verification and an encrypted data channel. Upload errors
    are logged and never interrupt the acquisition.

    Parameters
    ----------
    settings : Settings
        FTP server, credentials and interval.
    datafile : DataFile
        Writer of the file to upload.
    """

    def __init__(self, settings: Settings, datafile: DataFile) -> None:
        super().__init__(name="ftps-uploader", daemon=True)
        self.__settings = settings
        self.__datafile = datafile
        self.__stopped = threading.Event()

    def run(self) -> None:
        while not self.__stopped.wait(self.__settings.ftp_interval):
            self.upload()

    def stop(self) -> None:
        """Ask the thread to end; an upload in progress is completed."""
        self.__stopped.set()

    def upload(self) -> bool:
        """
        Upload the current data file now.

        Returns
        -------
        bool
            Whether the file was uploaded.
        """
        path = self.__datafile.current_path
        with self.__datafile.lock:
            try:
                content = path.read_bytes()
            except FileNotFoundError:
                logger.debug("Nothing to upload yet: %s does not exist", path)
                return False
        settings = self.__settings
        try:
            with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=60) as ftp:
                ftp.connect(settings.ftp_host, settings.ftp_port)
                ftp.login(settings.ftp_user, settings.ftp_password)
                ftp.prot_p()
                if settings.ftp_remote_dir:
                    ftp.cwd(settings.ftp_remote_dir)
                ftp.storbinary(f"STOR {path.name}", io.BytesIO(content))
        except ftplib.all_errors as exc:
            logger.warning("Upload of %s to %s failed: %s", path.name, settings.ftp_host, exc)
            return False
        logger.info("Uploaded %s to %s", path.name, settings.ftp_host)
        return True
