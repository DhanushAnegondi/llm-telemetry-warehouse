FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
RUN pip install --no-cache-dir pika==1.5.1 && useradd -u 1000 -m app
WORKDIR /app
COPY src ./src
USER app
