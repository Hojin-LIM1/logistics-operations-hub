FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings_production

WORKDIR /app

COPY pyproject.toml README.md ./
COPY apps ./apps
COPY common ./common
COPY config ./config
COPY templates ./templates
COPY manage.py ./

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["python", "-m", "waitress", "--listen=0.0.0.0:8000", "config.wsgi:application"]
