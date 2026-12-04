FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && groupadd --system --gid 10001 studytask \
    && useradd --system --uid 10001 --gid studytask studytask \
    && mkdir -p /run/studytask-secrets \
    && chown studytask:studytask /run/studytask-secrets

COPY backend /app/backend
COPY frontend /app/frontend

WORKDIR /app/backend
USER studytask
CMD ["uvicorn", "studytask.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
