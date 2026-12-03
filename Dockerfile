# syntax=docker/dockerfile:1
FROM python:3.12.10-slim AS wheels
COPY requirements-windows.txt /requirements-windows.txt
RUN python -m pip download --disable-pip-version-check --no-cache-dir --only-binary=:all: \
    --platform win_amd64 --python-version 3.12 --implementation cp \
    --dest /wheels --requirement /requirements-windows.txt

# Fetch the official Win64 Python distribution without running a Windows installer.
RUN python - <<'PY'
from hashlib import sha256
from io import BytesIO
from urllib.request import urlopen
from zipfile import ZipFile

url = "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg"
with urlopen(url, timeout=90) as response:
    data = response.read()
expected_hash = "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"
if sha256(data).hexdigest() != expected_hash:
    raise SystemExit("The downloaded Win64 Python package differs from the expected SHA-256.")
with ZipFile(BytesIO(data)) as package:
    files = [member for member in package.namelist() if member.startswith("tools/")]
    package.extractall("/win-python", members=files)
PY

FROM ubuntu:24.04 AS windows-builder

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl wine wine64 xauth xvfb \
    && rm -rf /var/lib/apt/lists/*

ENV WINEARCH=win64 \
    WINEPREFIX=/opt/wine-prefix \
    WINEDEBUG=-all \
    WINEDLLOVERRIDES="mscoree,mshtml=" \
    PYTHONHASHSEED=0

WORKDIR /workspace
COPY --from=wheels /win-python/ /opt/python/
COPY requirements-windows.txt .
COPY --from=wheels /wheels/ /wheels/
RUN xvfb-run -a wine /opt/python/tools/python.exe -m ensurepip \
    && xvfb-run -a wine /opt/python/tools/python.exe -m pip install --no-index --no-cache-dir \
        --find-links 'Z:\wheels' --requirement requirements-windows.txt

COPY agromig/ agromig/
COPY packaging/ packaging/
RUN xvfb-run -a wine /opt/python/tools/python.exe -X utf8 packaging/freeze.py

FROM scratch AS windows-executables
COPY --from=windows-builder /workspace/dist/windows-x64/ /
