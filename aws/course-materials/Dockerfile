FROM node:22-bookworm-slim AS node
FROM python:3.11-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY aws/course-materials/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
RUN groupadd --gid 10001 prompthive && useradd --uid 10001 --gid prompthive \
    --create-home --home-dir /home/prompthive --shell /usr/sbin/nologin prompthive
COPY abscribe_backend/course_materials_pipeline/package.json abscribe_backend/course_materials_pipeline/package-lock.json ./course_materials_pipeline/
RUN cd course_materials_pipeline && npm ci --omit=dev
# Code only. No .env, credential files, raw PDFs, job records or local node_modules.
COPY abscribe_backend/course_materials_pipeline/scripts/ ./course_materials_pipeline/scripts/
COPY abscribe_backend/course_materials_pipeline/schemas/ ./course_materials_pipeline/schemas/
COPY abscribe_backend/course_materials_pipeline/document-context.mjs abscribe_backend/course_materials_pipeline/document-id-utils.mjs ./course_materials_pipeline/
COPY abscribe_backend/course_materials_pipeline/UPSTREAM.json ./course_materials_pipeline/
COPY abscribe_backend/abscribe_backend/__init__.py abscribe_backend/abscribe_backend/course_materials_api.py ./abscribe_backend/
COPY abscribe_backend/abscribe_backend/services/__init__.py ./abscribe_backend/services/
COPY abscribe_backend/abscribe_backend/services/course_materials*.py abscribe_backend/abscribe_backend/services/course_materials*.mjs ./abscribe_backend/services/
COPY aws/course-materials/launch.py aws/course-materials/manage.py aws/course-materials/storage.py /app/
COPY abscribe_backend/abscribe_backend/shared_api.py ./abscribe_backend/
COPY abscribe_backend/abscribe_backend/api_gateway.py ./abscribe_backend/
COPY abscribe_backend/abscribe_backend/database/ ./abscribe_backend/database/
COPY abscribe_backend/abscribe_backend/models/ ./abscribe_backend/models/
COPY abscribe_backend/abscribe_backend/services/document_service.py abscribe_backend/abscribe_backend/services/chunk_service.py abscribe_backend/abscribe_backend/services/version_service.py abscribe_backend/abscribe_backend/services/recipe_service.py abscribe_backend/abscribe_backend/services/prompt_library_firestore.py abscribe_backend/abscribe_backend/services/event_logger.py abscribe_backend/abscribe_backend/services/feedback*.py ./abscribe_backend/services/
COPY aws/shared/storage.py /app/shared_storage.py
COPY aws/shared/backup.py /app/shared_backup.py
USER 10001:10001
ENTRYPOINT ["python", "/app/launch.py"]
