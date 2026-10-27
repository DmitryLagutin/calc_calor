FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# ffmpeg нужен, чтобы привести запись с iPhone (mp4) к формату,
# который распознавание читает потоком
RUN apt-get update     && apt-get install -y --no-install-recommends ffmpeg     && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir .

COPY webapp ./webapp

# Каталог данных монтируется томом из docker-compose. Объявлять VOLUME
# в образе не нужно: docker-compose 1.29 на сервере из-за этого падает
# при пересоздании контейнера (KeyError: 'ContainerConfig').

CMD ["python", "-m", "app.main"]
