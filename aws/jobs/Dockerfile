FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    QUESTION_DIFFICULTY_DATA_QUALITY_LOG=/tmp/data-quality/events.jsonl
RUN apt-get update && apt-get install -y --no-install-recommends \
    r-base r-base-dev g++ gfortran cmake pkg-config libuv1-dev \
    libcurl4-openssl-dev libssl-dev libxml2-dev \
    && rm -rf /var/lib/apt/lists/*
# Install at build time. Scoring must not depend on installing R packages mid-job.
# Current CRAN Deriv requires newer R than Debian bookworm provides. Use the
# verified CRAN release compatible with R 4.2, without changing the scoring code.
ADD --checksum=sha256:01b82a52dc5eb395142c17e062878f5022b68a34725ba0dcdf55c1f61ea4ba72 https://cran.r-project.org/src/contrib/Archive/Deriv/Deriv_4.1.6.tar.gz /tmp/Deriv.tar.gz
RUN --mount=type=cache,id=prompthive-r42-amd64,target=/var/cache/r-library \
    rm -rf /var/cache/r-library/00LOCK* && \
    Rscript -e '.libPaths(c("/var/cache/r-library", .libPaths())); if (!requireNamespace("Deriv", quietly=TRUE)) install.packages("/tmp/Deriv.tar.gz", repos=NULL, type="source"); needed <- c("mirt", "jsonlite"); missing <- needed[!vapply(needed, requireNamespace, logical(1), quietly=TRUE)]; if (length(missing)) install.packages(missing, repos="https://cloud.r-project.org", Ncpus=2); stopifnot(requireNamespace("mirt"), requireNamespace("jsonlite"))' && \
    cp -a /var/cache/r-library/. /usr/local/lib/R/site-library/
WORKDIR /opt/prompthive
COPY aws/api/requirements.txt /tmp/api/requirements.txt
COPY aws/jobs/requirements.txt /tmp/jobs/requirements.txt
RUN pip install --no-cache-dir -r /tmp/jobs/requirements.txt
COPY abscribe_backend/abscribe_backend/__init__.py abscribe_backend/abscribe_backend/serverless_api.py ./abscribe_backend/
COPY abscribe_backend/abscribe_backend/services/__init__.py abscribe_backend/abscribe_backend/services/cloud_jobs.py abscribe_backend/abscribe_backend/services/cloud_difficulty_worker.py abscribe_backend/abscribe_backend/services/chatgpt_service.py abscribe_backend/abscribe_backend/services/latex_converter_service.py ./abscribe_backend/services/
COPY abscribe_backend/abscribe_backend/services/cloud_events.py abscribe_backend/abscribe_backend/services/event_logger.py ./abscribe_backend/services/
COPY abscribe_backend/abscribe_backend/services/question_difficulty/*.py abscribe_backend/abscribe_backend/services/question_difficulty/run_rasch.R ./abscribe_backend/services/question_difficulty/
# Only tracked calibration reference assets, no run archives or private documents.
COPY abscribe_backend/abscribe_backend/services/question_difficulty/anchors/ ./abscribe_backend/services/question_difficulty/anchors/
COPY abscribe_backend/abscribe_backend/services/question_difficulty/reference/human_item_params.csv ./abscribe_backend/services/question_difficulty/reference/
COPY abscribe_backend/abscribe_backend/models/__init__.py abscribe_backend/abscribe_backend/models/oatutor_hints.py ./abscribe_backend/models/
USER 65534:65534
CMD ["python", "-m", "abscribe_backend.services.cloud_difficulty_worker"]
