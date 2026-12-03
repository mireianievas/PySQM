# PySQM

PySQM reads a [Unihedron SQM-LE](http://unihedron.com/projects/sqm-le/) sky quality meter over the network. It stores night sky brightness measurements in `.dat` files that follow the [community standard for skyglow observations](http://www.darksky.org/NSBM/sdf1.0.pdf) (NSBM 1.0). It can also upload the current night's file to an FTP server over TLS at a fixed interval.

It is written for Python 3 using only the standard library, and runs as a Docker container.

- [Overview](#overview)
- [Installation](#installation)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)
  - [Startup](#startup)
- [Details](#details)
  - [Data files](#data-files)
  - [Measurements](#measurements)
  - [FTPS upload](#ftps-upload)
  - [Development](#development)
  - [Credits](#credits)

## Overview

- Continuous acquisition from an SQM-LE over TCP (port 10001), with automatic discovery on the local network if no address is given.
- Each measurement is the outlier-filtered average of several readings.
- Monthly, daily (per night) and "current" `.dat` files in the NSBM 1.0 format.
- Optional periodic upload of the current file with explicit FTPS (certificate verification and encrypted data channel).
- Configuration through environment variables only. No runtime dependencies besides Python 3.

## Installation

### Prerequisites

- An SQM-LE reachable over TCP from the host running PySQM.
- Docker with Compose, or Python 3.10 or later (the Docker image uses Python 3.15).

### Configuration

All settings are environment variables. With Docker, copy [`app.env.example`](app.env.example) to `app.env` and edit it.

| Variable | Default | Description |
|---|---|---|
| `PYSQM_OBSERVATORY_NAME` | **required** | Short observatory name, used in file names (e.g. `SCHIAP`). |
| `PYSQM_LATITUDE` | **required** | Latitude in degrees, north positive. Written as given in the header. |
| `PYSQM_LONGITUDE` | **required** | Longitude in degrees, east positive. Written as given in the header. |
| `PYSQM_ALTITUDE` | **required** | Altitude in metres. Written as given in the header. |
| `PYSQM_DEVICE_ADDR` | *(empty)* | IP address or host name of the SQM-LE. If empty, the device is searched with a UDP broadcast. |
| `PYSQM_DEVICE_ID` | `SQM_LE-<name>` | Instrument ID in the header. |
| `PYSQM_DEVICE_SHORTTYPE` | `SQM` | Device prefix in file names. |
| `PYSQM_LOCATION_NAME` | *(empty)* | Location name in the header. |
| `PYSQM_DATA_SUPPLIER` | *(empty)* | Data supplier (contact) in the header. |
| `PYSQM_OFFSET_CALIBRATION` | `0` | Cover offset written in the header. It is not applied to the data. |
| `PYSQM_MEASURES_TO_AVERAGE` | `5` | Readings averaged in each measurement. They are taken about 10 s apart. |
| `PYSQM_DELAY_BETWEEN_MEASURES` | `10` | Minimum seconds between the start of two measurements. |
| `PYSQM_LOCAL_TIMEZONE` | `0` | Fixed UTC offset of the local time, in hours. No daylight saving (e.g. `1` for Central Europe). |
| `PYSQM_DATA_DIR` | `/app/data` | Directory of the monthly and current files. |
| `PYSQM_DAILY_DATA_DIR` | `<data dir>/datos_diarios` | Directory of the daily files. |
| `PYSQM_LOG_LEVEL` | `INFO` | Log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `PYSQM_FTP_HOST` | *(empty)* | FTP server for the upload. Leave empty to disable it. |
| `PYSQM_FTP_PORT` | `21` | FTP server port. |
| `PYSQM_FTP_USER` | *(empty)* | FTP user. Empty means anonymous. |
| `PYSQM_FTP_PASSWORD` | *(empty)* | FTP password. |
| `PYSQM_FTP_REMOTE_DIR` | *(empty)* | Remote directory to upload into. Empty means the login directory. |
| `PYSQM_FTP_INTERVAL` | `600` | Seconds between two uploads. |

### Startup

With Docker Compose, using the published image `ghcr.io/societa-astronomica-g-v-schiaparelli/pysqm`:

```bash
docker compose up -d
```

Data is written to `./data`. To build and run the image from the local sources instead:

```bash
docker compose -f compose.yaml -f compose-local.yaml up -d --build
```

Without Docker, set the variables in the environment and run, from the repository root:

```bash
python3 -m pysqm
```

PySQM runs until it receives SIGINT or SIGTERM. If the device does not answer, it keeps retrying.

## Details

### Data files

A night runs from local noon to the next local noon. Local time is UTC plus `PYSQM_LOCAL_TIMEZONE`. Each measurement is appended to two files, and a copy of the night file is then made:

| File | Path | Content |
|---|---|---|
| Monthly | `<data dir>/<short>_<name>_YYYY-MM.dat` | All nights starting in that month. |
| Daily | `<daily dir>/YYYYMMDD_120000_<short>-<name>.dat` | One night, named after the date of its first noon. |
| Current | `<data dir>/<short>_<name>.dat` | Copy of the current night's daily file, replaced atomically after each measurement. |

Monthly and daily files start with the 35-line NSBM 1.0 header. It holds the site, the device serial number and firmware, and the raw `ix`, `rx` and `cx` test readouts taken at startup. Each measurement is one line:

```
2026-12-03T22:15:30.000;2026-12-03T23:15:30.000;12.50;0.000;2.000;19.290
```

The fields are UTC date and time, local date and time, temperature (°C), counts, frequency (Hz) and sky brightness (mag/arcsec²).

### Measurements

Each measurement averages `PYSQM_MEASURES_TO_AVERAGE` readings. Each reading is itself a rolling average of the device's last 8 sensor samples.

- Readings come from `r1x` on firmware feature 58 or later, and from `rx` on older firmware. `r1x` also says whether a reading is fresh or stale: in a very dark sky the sensor needs several seconds per sample, so the device can return the same value again.
- Stale readings are ignored. If all the readings of a measurement are stale, the most recent one is used.
- Saturated readings (0.00 mag/arcsec² or less, the sensor's upper brightness limit) are ignored. If all readings are saturated, as in daylight, no record is written; the log notes when recording stops and resumes.
- For each quantity, readings further than min(20% of the median, 3σ + 0.1) from the median are discarded. The rest are averaged; if none remain, the median is used.
- Brightness is averaged as flux and converted back to mag/arcsec².
- At frequencies below 30 Hz, the frequency is computed from the measured period, which is more accurate.
- The timestamp is the middle of the acquisition.

Following the SQM-LE manual, every command opens its own TCP connection and closes it as soon as the answer is read. The device serves one connection at a time, so between readings it stays free for other programs (e.g. Unihedron Device Manager). Commands that get no valid answer are retried up to 10 times, 2 s apart. A failed measurement is skipped, never written. The header always shows the `rx` test readout, as the standard requires.

### FTPS upload

When `PYSQM_FTP_HOST` is set, a background thread uploads the current file every `PYSQM_FTP_INTERVAL` seconds. It uses explicit FTPS (`AUTH TLS`), verifies the server certificate against the system CAs and protects the data channel (`PROT P`). The remote file has the same name as the local one (e.g. `SQM_SCHIAP.dat`). A failed upload is logged and retried at the next interval; it never stops the acquisition.

### Development

```bash
pip install -r requirements-dev.txt
python -m pytest
black --check --line-length 120 .
isort --check-only --profile black --line-length 120 .
```

The tests include a fake SQM-LE TCP server, so no device is needed. The Docker image is published to GitHub Container Registry by the [Docker publish](.github/workflows/docker-publish.yml) workflow on every release.

### Credits

PySQM was originally written by Mireia Nievas (UCM), with contributions from Jaime Zamorano (UCM), Laura Barbas (OAN) and Pablo de Vicente (OAN). It is maintained by the Società Astronomica G.V. Schiaparelli. Released under the GNU GPL v3 or later, see [LICENSE.txt](LICENSE.txt).
