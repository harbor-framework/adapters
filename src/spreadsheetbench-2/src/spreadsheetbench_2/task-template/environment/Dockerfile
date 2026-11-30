FROM python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-calc libreoffice-draw python3-uno fonts-liberation fonts-dejavu-core git bash && rm -rf /var/lib/apt/lists/*
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir \
    openpyxl==3.1.5 tqdm==4.67.1 openai==1.109.1 Pillow==11.3.0 \
    numpy==2.4.6 pandas==3.1.1 matplotlib==3.11.2 xlsxwriter==3.3.3
WORKDIR /workspace
COPY office.py /opt/ssb2/office.py
# Agent workbook
COPY input.xlsx mode /tmp/source/
RUN mkdir -p /workspace/output && if [ "$(cat /tmp/source/mode)" = numeric ]; then /usr/bin/python3 /opt/ssb2/office.py recalc /tmp/source/input.xlsx /workspace/input.xlsx; else cp /tmp/source/input.xlsx /workspace/input.xlsx; fi && rm -rf /tmp/source
