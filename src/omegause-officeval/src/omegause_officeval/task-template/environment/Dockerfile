FROM python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer libreoffice-impress libreoffice-calc python3-uno fonts-liberation fonts-noto-cjk ffmpeg poppler-utils git bash && rm -rf /var/lib/apt/lists/*
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir \
    python-docx==1.2.0 python-pptx==1.0.2 openpyxl==3.1.5 XlsxWriter==3.3.3 \
    pdfplumber==0.11.11 pypdfium2==5.15.2 pypdf==7.1.1 lxml==6.1.3 \
    Pillow==13.0.0 numpy==2.2.6 opencv-python-headless==4.11.0.86 pyopenvba==6.6.0 \
    reportlab==5.1.0
WORKDIR /workspace
# Agent inputs
COPY input/ /workspace/input/
RUN mkdir -p /workspace/output
