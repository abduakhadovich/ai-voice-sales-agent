# AI Voice Sales Agent
#
# Standart buyruq: production backend (APP_ENV=production). Sirlar berilmasa
# servis ataylab ishga tushmaydi. Laboratoriya uchun: docker compose up lab
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production \
    BIND_HOST=0.0.0.0

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

RUN useradd --create-home --uid 10001 app
COPY --chown=app:app app ./app
COPY --chown=app:app data ./data
COPY --chown=app:app run_lab.py ./
RUN mkdir -p var && chown app:app var

USER app
VOLUME ["/app/var"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# 1 worker: suhbat sessiyalari xotirada saqlanadi
CMD ["sh", "-c", "exec uvicorn app.backend.app:app --host \"$BIND_HOST\" --port 8000 --workers 1 --proxy-headers"]
