FROM python:3.12-slim

ARG PIP_INDEX_URL=https://download.pytorch.org/whl/cpu

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" -r /app/requirements.txt
COPY benchmark.py /app/benchmark.py

ENTRYPOINT ["python", "/app/benchmark.py"]
