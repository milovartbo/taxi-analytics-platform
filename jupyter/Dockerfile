FROM quay.io/jupyter/base-notebook:2026-07-28

COPY requirements.txt /tmp/taxi-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/taxi-requirements.txt
