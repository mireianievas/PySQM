# PySQM container
# SPDX-License-Identifier: GPL-3.0-or-later

FROM python:3.15-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYSQM_DATA_DIR=/app/data

WORKDIR /app
COPY pysqm /app/pysqm
RUN mkdir -p /app/data && chown 1000:1000 /app/data

USER 1000:1000
VOLUME /app/data

CMD ["python", "-m", "pysqm"]
