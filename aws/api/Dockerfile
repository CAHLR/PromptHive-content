FROM public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 AS adapter
FROM python:3.11-slim
COPY --from=adapter /lambda-adapter /opt/extensions/lambda-adapter
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AWS_LWA_PORT=8080 \
    AWS_LWA_READINESS_CHECK_PATH=/health AWS_LWA_INVOKE_MODE=response_stream
WORKDIR /var/task
COPY aws/api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
# Explicit source allowlist: never COPY the checkout, .env, credentials or private data.
COPY abscribe_backend/abscribe_backend/__init__.py abscribe_backend/abscribe_backend/serverless_api.py abscribe_backend/abscribe_backend/serverless_wsgi.py ./abscribe_backend/
COPY abscribe_backend/abscribe_backend/services/__init__.py abscribe_backend/abscribe_backend/services/chatgpt_service.py abscribe_backend/abscribe_backend/services/google_sheet_service.py abscribe_backend/abscribe_backend/services/latex_converter_service.py ./abscribe_backend/services/
COPY abscribe_backend/abscribe_backend/services/cloud_jobs.py ./abscribe_backend/services/
COPY abscribe_backend/abscribe_backend/services/cloud_events.py abscribe_backend/abscribe_backend/services/event_logger.py ./abscribe_backend/services/
COPY abscribe_backend/abscribe_backend/models/__init__.py abscribe_backend/abscribe_backend/models/oatutor_hints.py ./abscribe_backend/models/
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "2", "--timeout", "300", "--access-logfile", "-", "abscribe_backend.serverless_wsgi:app"]
