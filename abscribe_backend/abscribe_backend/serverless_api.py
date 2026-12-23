"""Standalone, stateless short-request API; no Mongo, job worker or campus startup."""
from __future__ import annotations

import importlib
import json
import logging
import math
import os
import tempfile
import time
from functools import lru_cache
from pathlib import Path

from flask import Flask, Response, jsonify, request, stream_with_context
from werkzeug.exceptions import HTTPException

logger = logging.getLogger(__name__)


def load_secret():
    """Load one existing Secrets Manager JSON secret, without logging its values."""
    secret_id = os.environ.get("PROMPTHIVE_API_SECRET_ARN")
    if not secret_id:
        return  # Local tests/development may supply environment and credential files.
    import boto3
    data = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=secret_id)["SecretString"])
    key = data.get("OPENAI_API_KEY")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("API secret must contain OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = key
    google = data.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if google:
        google = json.loads(google) if isinstance(google, str) else google
        if not isinstance(google, dict) or google.get("type") != "service_account":
            raise ValueError("GOOGLE_SERVICE_ACCOUNT_JSON must be a service account object")
        fd, filename = tempfile.mkstemp(prefix="prompthive-google-", suffix=".json")
        with os.fdopen(fd, "w") as file:
            json.dump(google, file)
        os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"] = filename
    os.environ["GOOGLE_ALLOW_INTERACTIVE_AUTH"] = "0"


@lru_cache(maxsize=1)
def runtime_services():
    os.environ["GOOGLE_ALLOW_INTERACTIVE_AUTH"] = "0"
    load_secret()
    chat = importlib.import_module("abscribe_backend.services.chatgpt_service")
    chat.client = chat.client.with_options(timeout=90, max_retries=1)
    sheets = importlib.import_module("abscribe_backend.services.google_sheet_service")
    return chat, sheets


def create_app(services=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
    from abscribe_backend.services.cloud_jobs import blueprint
    app.register_blueprint(blueprint())

    def deps():
        return services if services is not None else runtime_services()

    def body():
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            return None
        return value

    def messages(data):
        return (isinstance(data, dict) and isinstance(data.get("model", "gpt-4o"), str)
                and 0 < len(data.get("model", "gpt-4o")) <= 160
                and type(data.get("temperature", 0)) in (int, float)
                and math.isfinite(data.get("temperature", 0)) and 0 <= data.get("temperature", 0) <= 2
                and isinstance(data.get("difficultyFilter") or {}, dict)
                and isinstance(data.get("messages"), list)
                and bool(data["messages"]) and all(isinstance(m, dict) and m.get("role") in
                ("system", "user", "assistant", "tool", "developer") and "content" in m for m in data["messages"]))

    @app.errorhandler(Exception)
    def failure(error):
        if isinstance(error, HTTPException):
            return jsonify(error=error.description), error.code
        # Never return provider errors/tracebacks: they can contain request data.
        logger.error("API request failed (%s)", type(error).__name__)
        return jsonify(error="Upstream service failed. Check the AWS API logs and configuration."), 502

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="prompthive-short-api")

    @app.get("/chatGPT/models")
    def models():
        chat, _ = deps()
        return jsonify(models=chat.list_vision_capable_models(), default=chat.DEFAULT_GPT_MODEL)

    @app.post("/chatGPT/json")
    def structured():
        data = body()
        if not messages(data):
            return jsonify(error="Provide a nonempty messages array with role and content."), 400
        kind = data.get("type", "default")
        if kind not in ("default", "oatutor_hints", "oatutor_questions"):
            return jsonify(error="Unsupported response type."), 400
        # Calibration can exceed Lambda's lifetime. Never silently drop requested work.
        if kind == "oatutor_questions" and not data.get("isOpenEnded") and str((data.get("difficultyFilter") or {}).get("skipCalibration", "")).lower() not in ("true", "1", "yes"):
            return jsonify(error="Calibration requires the long-job backend. Use skipCalibration=true for generation only.", code="LONG_JOB_REQUIRED"), 409
        chat, _ = deps()
        started = time.monotonic()
        from .services.cloud_events import record
        try:
            result = chat.get_structured_output(messages=data["messages"], response_type=kind,
                model=data.get("model", "gpt-4o"), temperature=data.get("temperature", 0),
                isopen=data.get("isOpenEnded", False), difficulty_filter=data.get("difficultyFilter"))
        except Exception as exc:
            if kind == 'oatutor_questions':
                record('generation', started=started, payload=data, error=type(exc).__name__, actor=request.headers.get('X-PromptHive-Actor'),
                       session_id=request.headers.get('X-PromptHive-Session-Id'))
            raise
        response = jsonify(result)
        if kind == 'oatutor_questions':
            response.headers['X-PromptHive-Event-Log'] = record('generation', started=started,
                payload=data, result=result, actor=request.headers.get('X-PromptHive-Actor'),
                session_id=request.headers.get('X-PromptHive-Session-Id'))
        return response

    @app.post("/chatGPT/chat")
    def chat_stream():
        data = body()
        if not messages(data):
            return jsonify(error="Provide a nonempty messages array with role and content."), 400
        chat, _ = deps()
        stream = chat.get_chat(data["messages"], data.get("model", "gpt-4o"), data.get("type", "text"), data.get("temperature", 0))
        def events():
            try:
                for chunk in stream:
                    content = chunk.choices[0].delta.content or ""
                    # SSE requires every physical line to carry the data prefix.
                    yield "".join(f"data: {line}\n" for line in content.split("\n")) + "\n"
            except Exception as error:
                logger.error("Stream interrupted (%s)", type(error).__name__)
                yield 'event: error\ndata: {"error":"Generation stream interrupted."}\n\n'
            finally:
                close = getattr(stream, "close", None)
                if close:
                    close()
        return Response(stream_with_context(events()), mimetype="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.get("/api/google-sheets/<operation>")
    def sheets_read(operation):
        handlers = {"data": "get_sheet_data", "titles": "get_sheet_titles", "file-name": "get_file_name"}
        if operation not in handlers:
            return jsonify(error="Not found"), 404
        spreadsheet = request.args.get("spreadsheetId")
        if not spreadsheet or operation == "data" and not request.args.get("range"):
            return jsonify(error="Spreadsheet ID and a range for data reads are required."), 400
        _, sheets = deps()
        handler = getattr(sheets, handlers[operation])
        if operation == "data":
            criteria = json.loads(request.args["filter_criteria"]) if request.args.get("filter_criteria") else None
            result = handler(spreadsheet, request.args["range"], filter_criteria=criteria)
        else:
            result = handler(spreadsheet)
        # Keep existing JSON shapes, including {error}, which the UI checks.
        return jsonify(result)

    @app.post("/api/google-sheets/<operation>")
    def sheets_write(operation):
        data = body() or {}
        fields = {"append": ("spreadsheetId", "range", "values"), "create": ("spreadsheetId", "sheetTitle"),
                  "update-columns": ("spreadsheetId", "range", "values"), "delete-rows": ("spreadsheetId", "sheetName", "startIndex", "endIndex")}
        handlers = {"append": "append_rows", "create": "create_new_sheet", "update-columns": "update_columns", "delete-rows": "delete_rows"}
        if operation not in fields:
            return jsonify(error="Not found"), 404
        if any(data.get(field) is None or data.get(field) == "" for field in fields[operation]):
            return jsonify(error="Missing required sheet operation fields."), 400
        if operation == "delete-rows" and (any(type(data[k]) is not int for k in ("startIndex", "endIndex")) or not 0 <= data["startIndex"] < data["endIndex"]):
            return jsonify(error="Row indices must be integers with 0 <= startIndex < endIndex."), 400
        _, sheets = deps()
        return jsonify(getattr(sheets, handlers[operation])(*(data[field] for field in fields[operation])))

    return app
