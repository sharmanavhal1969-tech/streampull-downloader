FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY downloader.py server.py ./
COPY public ./public

ENV HOST=0.0.0.0
ENV PORT=8765

EXPOSE 8765

CMD ["python", "server.py"]
