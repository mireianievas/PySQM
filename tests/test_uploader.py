from dataclasses import replace
from unittest import mock

import pytest

from pysqm.datafile import DataFile
from pysqm.uploader import FTPSUploader


@pytest.fixture
def ftp_settings(settings):
    return replace(settings, ftp_host="ftp.example.com", ftp_user="user", ftp_password="secret", ftp_remote_dir="sqm")


def test_upload(ftp_settings, metadata, measurement):
    ftp_settings.daily_data_dir.mkdir()
    datafile = DataFile(ftp_settings, metadata)
    datafile.write(measurement)
    with mock.patch("pysqm.uploader.ftplib.FTP_TLS") as ftp_class:
        assert FTPSUploader(ftp_settings, datafile).upload()
    ftp = ftp_class.return_value.__enter__.return_value
    ftp.connect.assert_called_once_with("ftp.example.com", 21)
    ftp.login.assert_called_once_with("user", "secret")
    ftp.prot_p.assert_called_once_with()
    ftp.cwd.assert_called_once_with("sqm")
    command, content = ftp.storbinary.call_args.args
    assert command == "STOR SQM_SCHIAP.dat"
    assert content.getvalue() == datafile.current_path.read_bytes()


def test_upload_without_data(ftp_settings, metadata):
    with mock.patch("pysqm.uploader.ftplib.FTP_TLS") as ftp_class:
        assert not FTPSUploader(ftp_settings, DataFile(ftp_settings, metadata)).upload()
    ftp_class.assert_not_called()


def test_upload_error_is_logged(ftp_settings, metadata, measurement, caplog):
    ftp_settings.daily_data_dir.mkdir()
    datafile = DataFile(ftp_settings, metadata)
    datafile.write(measurement)
    with mock.patch("pysqm.uploader.ftplib.FTP_TLS") as ftp_class:
        ftp_class.return_value.__enter__.return_value.login.side_effect = OSError("refused")
        assert not FTPSUploader(ftp_settings, datafile).upload()
    assert "refused" in caplog.text
