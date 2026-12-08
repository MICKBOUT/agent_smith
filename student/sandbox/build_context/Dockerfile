FROM python:3.10-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /code

COPY worker.py .
COPY sandbox_utils.py .

CMD ["python", "worker.py"]
