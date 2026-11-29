FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PORT=8081

WORKDIR /app
RUN useradd -m -u 1000 appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
USER appuser

EXPOSE 8081
CMD ["sh", "-c", "uvicorn voicebank_agent.main:app --host 0.0.0.0 --port ${PORT:-8081}"]