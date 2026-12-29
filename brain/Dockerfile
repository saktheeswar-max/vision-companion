FROM python:3.11-slim

WORKDIR /app

COPY brain/requirements.txt /app/brain/requirements.txt
RUN pip install --no-cache-dir -r /app/brain/requirements.txt

COPY brain /app/brain

ENV PYTHONUNBUFFERED=1
ENV VISION_DATA_DIR=/app/data
ENV VISION_MODELS_DIR=/app/models
ENV PORT=8080

EXPOSE 8080

CMD ["sh", "-c", "uvicorn brain.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
