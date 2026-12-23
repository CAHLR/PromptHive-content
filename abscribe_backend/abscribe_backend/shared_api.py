"""Firestore prompt library and Mongo document workflows using existing models/services and instructor sessions.

No campus imports/startup, new storage format, or second login system.
"""
from __future__ import annotations
import json
import fcntl
import os
import uuid
from typing import List, Optional
from urllib.parse import unquote
from flask import Blueprint, Response, current_app, g, jsonify, request
from mongoengine import DoesNotExist, ValidationError
from mongoengine.connection import ConnectionFailure
from mongoengine.errors import OperationError
from pymongo.errors import PyMongoError
import abscribe_backend.services.recipe_service as recipe_service
from abscribe_backend.course_materials_api import authorize, get_store
from abscribe_backend.services.course_materials import MaterialError
from abscribe_backend.services.course_materials_auth import audit_author_request

from abscribe_backend.models.authentication_models.user import Role, User
from abscribe_backend.models.chunk import Chunk
from abscribe_backend.models.document import Document
from abscribe_backend.models.version import Version
from abscribe_backend.services.chunk_service import (
    add_chunk,
    get_chunk,
    get_chunks,
    remove_chunk,
)
from abscribe_backend.services.document_service import (
    create_document,
    delete_document,
    get_document,
    get_documents,
    update_document,
)
from abscribe_backend.services.feedback_item_chunk_service import (
    add_chunk_feedback,
    get_chunk_feedback,
    get_chunk_feedbacks,
    remove_chunk_feedback,
)
from abscribe_backend.services.feedback_item_document_service import (
    add_doc_feedback,
    get_doc_feedback,
    get_doc_feedbacks,
    remove_doc_feedback,
)
from abscribe_backend.services.feedback_item_version_service import (
    add_version_feedback,
    get_version_feedback,
    get_version_feedbacks,
    remove_version_feedback,
)
from abscribe_backend.services.prompt_library_firestore import (
    LibraryUnavailable,
    archive_all_prompts,
    archive_prompt,
    archive_with_admin,
    commit_prompt_hint,
    commit_scratchpad_prompt_hint, get_active_prompt_hints,
    get_all_active_prompts,
    toggle_like_prompt_hint,
    trace_prompt,
    update_lessons_tested_on_prompt_hint,
    visualise_scratchpad_prompt_tree, visualize_prompt_tree,
)
from abscribe_backend.services.version_service import (
    add_version,
    remove_version,
    update_version,
)

shared = Blueprint('shared', __name__, url_prefix='/api/shared')

@shared.record_once
def initialize_firestore(_state):
    from abscribe_backend.services import event_logger
    event_logger.init()

@shared.before_request
def require_instructor():
    if request.method == 'OPTIONS': return None
    # The existing gate verifies session/account revocation, origin and CSRF header.
    author_library = request.path.startswith('/api/shared/api/prompt-library/')
    authorize(allow_author=author_library or request.path == '/api/shared/identity')
    if request.content_length and request.content_length > 4 * 1024 * 1024:
        raise MaterialError('Shared request exceeds 4 MB.', 413)
    if not request.path.startswith('/api/shared/api/prompt-library/') and not os.environ.get('PROMPTHIVE_MONGO_URI'):
        raise MaterialError('Shared database is not configured.', 503)
    if getattr(g, 'author_session_id', None) and request.endpoint == 'shared.archive_prompt_in_library':
        raise MaterialError('An instructor account is required to archive a prompt.', 403)
    if '-admin-' in request.path or request.path.endswith('-vfr567uhfr'):
        if g.material_courses is not None:
            raise MaterialError('Administrator access is required.', 403)
    if request.method not in ('GET', 'HEAD') and request.path.startswith('/api/shared/api/prompt-library/'):
        data = request.get_json(silent=True)
        if not isinstance(data, dict): raise MaterialError('A JSON object is required.')
        data['userId'] = g.material_user
        if getattr(g, 'author_session_id', None):
            data['userName'] = g.material_user
    lock=(get_store().directory/'shared-database.lock').open('a')
    try: fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise MaterialError('Shared storage backup is in progress. Retry shortly.',503)
    g.shared_database_lock=lock
    document_id = (request.view_args or {}).get('document_id')
    if document_id:
        document = get_document(document_id)
        if document is None: raise MaterialError('Document not found.', 404)
        if document.owner and g.material_courses is not None and document.owner.email != g.material_user:
            raise MaterialError('Document access denied.', 403)

shared.after_request(audit_author_request)


@shared.teardown_request
def release_database_lock(_error):
    lock=g.pop('shared_database_lock',None)
    if lock:
        fcntl.flock(lock,fcntl.LOCK_UN)
        lock.close()

@shared.errorhandler(MaterialError)
def material_error(error): return jsonify(error=str(error)), error.status

@shared.errorhandler(LibraryUnavailable)
def library_error(error):
    current_app.logger.error('Firestore prompt library unavailable: %s', type(error).__name__)
    return jsonify(error='Prompt library unavailable; check Firestore credentials and access. The save was not confirmed.'), 503

@shared.errorhandler(ConnectionFailure)
@shared.errorhandler(OperationError)
@shared.errorhandler(PyMongoError)
def database_error(error):
    current_app.logger.error('Shared database operation failed: %s', type(error).__name__)
    return jsonify(error='Shared database unavailable; operation was not confirmed. Retry after reconnecting.'), 503

@shared.errorhandler(ValidationError)
@shared.errorhandler(ValueError)
@shared.errorhandler(KeyError)
@shared.errorhandler(TypeError)
def invalid_input(error): return jsonify(error='Invalid shared data: '+str(error)), 400

@shared.get('/identity')
def identity(): return jsonify(userId=g.material_user, admin=g.material_courses is None)

@shared.get('/health')
def health():
    from mongoengine.connection import get_db
    get_db().command('ping')
    from abscribe_backend.services import event_logger
    return jsonify(status='ok', service='prompthive-shared', storage='mongodb',
                   promptStorage='firestore', promptLibraryConfigured=event_logger.is_enabled())

@shared.get('/documents')
def documents_list():
    items = get_documents(request.args.get('query',''), request.args.get('filter',''))
    result=[]; pending=None
    for d in items:
        if isinstance(d,str): pending=d; continue
        if d.owner and g.material_courses is not None and d.owner.email != g.material_user: continue
        if pending is not None: result.append(pending); pending=None
        result.append(d.to_dict())
    return jsonify(result)

@shared.post('/documents')
def document_create():
    data=request.get_json()
    if not isinstance(data.get('content'),str): raise MaterialError('Content is required.')
    document=create_document(data['content'], data.get('name') or 'Untitled')
    # Retain shared lab documents as unowned, as the old UI did. All access is now
    # behind instructor sign-in; existing owned documents keep their ownership.
    return Response(document.to_json(),status=201,content_type='application/json')

@shared.get('/documents/<document_id>')
def document_get(document_id): return Response(get_document(document_id).to_json(),content_type='application/json')

@shared.put('/documents/<document_id>')
def document_update(document_id):
    data=request.get_json(); document=update_document(document_id,data.get('content'),data.get('name'))
    if not document: raise MaterialError('Content or name is required.')
    return jsonify(document.to_dict())

@shared.delete('/documents/<document_id>')
def document_delete(document_id):
    delete_document(document_id)
    return jsonify(result='Document deleted')

@shared.route("/documents/<document_id>/chunks", methods=["GET"])
def get_chunks_route(document_id: str) -> Response:
    chunks: Optional[list[Chunk]] = get_chunks(document_id)
    if chunks is not None:
        response_data = [chunk.to_dict() for chunk in chunks]
        return Response(json.dumps(response_data), content_type="application/json"), 200
    else:
        return jsonify({"error": "Document not found"}), 404


@shared.route("/documents/<document_id>/chunks", methods=["POST"])
def add_chunk_route(document_id: str) -> Response:
    chunk_data: Optional[str] = request.json.get("chunk_data")
    if chunk_data is None:
        return jsonify({"error": "Chunk data is required"}), 400

    chunk: Optional[Chunk] = add_chunk(document_id, chunk_data)
    if chunk:
        return Response(chunk.to_json(), status=201, content_type="application/json")
    else:
        return jsonify({"error": "Document not found"}), 404


@shared.route("/documents/<document_id>/chunks/<int:chunk_index>", methods=["GET"])
def get_chunk_route(document_id: str, chunk_index: int) -> Response:
    chunk: Optional[Chunk] = get_chunk(document_id, chunk_index)
    if chunk:
        return Response(chunk.to_json(), content_type="application/json"), 200
    else:
        return jsonify({"error": "Chunk not found"}), 404


@shared.route("/documents/<document_id>/chunks/<int:chunk_index>", methods=["DELETE"])
def remove_chunk_route(document_id: str, chunk_index: int) -> Response:
    chunk: Optional[Chunk] = remove_chunk(document_id, chunk_index)
    if chunk:
        return Response(chunk.to_json(), content_type="application/json"), 200
    else:
        return jsonify({"error": "Chunk not found"}), 404


@shared.route(
    "/documents/<document_id>/chunks/<int:chunk_index>/versions", methods=["POST"]
)
def add_version_route(document_id: str, chunk_index: int) -> Response:
    version_data: Optional[str] = request.json.get("version_data")
    if version_data is None:
        return jsonify({"error": "Version data is required"}), 400

    version: Optional[Version] = add_version(document_id, chunk_index, version_data)
    if version:
        return Response(version.to_json(), status=201, content_type="application/json")
    else:
        return jsonify({"error": "Failed to add version"}), 404


@shared.route(
    "/documents/<document_id>/chunks/<int:chunk_index>/versions", methods=["PUT"]
)
def update_version_route(document_id: str, chunk_index: int) -> Response:
    version_data: Optional[dict] = request.json.get("version_data")
    version_index: Optional[int] = request.json.get("version_index")

    if version_data is None or "text" not in version_data or version_index is None:
        return jsonify({"error": "Version data and index are required"}), 400

    updated_text: str = version_data["text"]

    version: Optional[Version] = update_version(
        document_id, chunk_index, version_index, updated_text
    )
    if version:
        return Response(version.to_json(), content_type="application/json"), 200
    else:
        return jsonify({"error": "Version not found"}), 404


@shared.route(
    "/documents/<document_id>/chunks/<int:chunk_index>/versions/<int:version_index>",
    methods=["DELETE"],
)
def remove_version_route(
    document_id: str, chunk_index: int, version_index: int
) -> Response:
    version: Optional[Version] = remove_version(document_id, chunk_index, version_index)
    if version:
        return Response(version.to_json(), content_type="application/json"), 200
    else:
        return jsonify({"error": "Version not found"}), 404


@shared.route(
    "/recipes/", defaults={"recipe_id": None}, methods=["GET"]
)  # I think this is necessary because there are several routes pointing here so there will be a redirect to the backslash.
@shared.route("/recipes/<string:recipe_id>", methods=["GET"])
def get_recipes(recipe_id: str | None = None) -> Response:
    """Endpoint for retrieving recipes from the database. If an id is passed in, a list of recipes matching that name
    will be retrieved. If an id is not passed in, every recipe will be retrieved."""
    if recipe_id is not None:
        recipe = recipe_service.get_recipe(recipe_id)
        if recipe:
            return recipe.to_dict()
        else:
            return Response(
                "An error occurred when retrieving this recipe for some reason.", 500
            )
    else:
        recipes = recipe_service.get_recipes()
        if recipes:
            return jsonify([recipe.to_dict() for recipe in recipes])
        else:
            current_app.logger.info(
                "We found no recipes when trying to get them all. There may be an error but there could also"
                + "just be no recipes."
            )
            return []


@shared.route("/recipes/create", methods=["POST"])
def create_recipe() -> Response:
    """Endpoint for adding recipes to the database. Send the data as part of the request body since it could be big."""
    data = request.get_json()
    recipe = recipe_service.create_recipe(
        data["id"], data["name"], data["prompt"], str(data["home_document_id"])
    )
    if recipe:
        return Response(
            response=json.dumps(recipe.to_dict()), status=200, mimetype="application/json"
        )
    else:
        return Response("Something went wrong with recipe creation", 500)


@shared.route("/recipes/update", methods=["POST"])
def update_recipe() -> Response:
    """Endpoint for updating recipes in the database. Send the data as part of the request body since it could be big."""
    data = request.get_json()
    recipe = recipe_service.update_recipe(
        data["recipe_id"], data["new_name"], data["new_prompt"]
    )
    if recipe:
        return Response(
            response=json.dumps(recipe.to_dict()), status=200, mimetype="application/json"
        )
    else:
        return Response(
            response="Something weird happened when we were trying to update the recipe.",
            status=500,
        )


@shared.route("/recipes/delete/<string:recipe_id>", methods=["DELETE"])
def delete_recipe(recipe_id: str) -> Response:
    """Endpoint for deleting a recipe from the database by a particular name."""
    success = recipe_service.delete_recipe(recipe_id)
    if success:
        return Response(status=200)
    else:
        return Response(
            response="Something went wrong when we tried deleting that recipe.",
            status=500,
        )


@shared.route("/documents/<document_id>/feedback", methods=["POST"])
def add_document_feedback_route(document_id: str) -> Response:
    """Endpoint for adding feedback to a document."""
    feedback_data = request.json
    feedback = add_doc_feedback(document_id, feedback_data)
    if feedback:
        return Response(feedback.to_json(), status=201, content_type="application/json")
    else:
        return jsonify({"error": "Failed to add feedback"}), 404


@shared.route("/documents/<document_id>/feedback", methods=["GET"])
def get_document_feedbacks_route(document_id: str) -> Response:
    """Endpoint for getting all feedbacks for a document."""
    feedbacks = get_doc_feedbacks(document_id)
    if feedbacks is not None:
        response_data = [feedback.to_dict() for feedback in feedbacks]
        return Response(json.dumps(response_data), content_type="application/json"), 200
    else:
        return jsonify({"error": "Document not found"}), 404


@shared.route("/documents/<document_id>/feedback/<feedback_id>", methods=["GET"])
def get_document_feedback_route(document_id: str, feedback_id: str) -> Response:
    """Endpoint for getting a feedback for a document."""
    feedback = get_doc_feedback(document_id, feedback_id)
    if feedback:
        return Response(feedback.to_json(), content_type="application/json"), 200
    else:
        return jsonify({"error": "Feedback not found"}), 404


@shared.route("/documents/<document_id>/feedback/<feedback_id>", methods=["DELETE"])
def remove_document_feedback_route(document_id: str, feedback_id: str) -> Response:
    """Endpoint for removing a feedback for a document."""
    feedback = remove_doc_feedback(document_id, feedback_id)
    if feedback:
        return jsonify({"result": "Feedback removed"}), 200
    else:
        return jsonify({"error": "Feedback not found"}), 404


@shared.route("/documents/<document_id>/chunks/<chunk_id>/feedback", methods=["POST"])
def add_chunk_feedback_route(document_id: str, chunk_id: str) -> Response:
    """Endpoint for adding feedback to a chunk."""
    feedback_data = request.json
    feedback = add_chunk_feedback(document_id, chunk_id, feedback_data)
    if feedback:
        return Response(feedback.to_json(), status=201, content_type="application/json")
    else:
        return jsonify({"error": "Failed to add feedback"}), 404


@shared.route("/documents/<document_id>/chunks/<chunk_id>/feedback", methods=["GET"])
def get_chunk_feedbacks_route(document_id: str, chunk_id: str) -> Response:
    """Endpoint for getting all feedbacks for a chunk."""
    feedbacks = get_chunk_feedbacks(document_id, chunk_id)
    if feedbacks is not None:
        response_data = [feedback.to_dict() for feedback in feedbacks]
        return Response(json.dumps(response_data), content_type="application/json"), 200
    else:
        return jsonify({"error": "Chunk not found"}), 404


@shared.route("/documents/<document_id>/versions/<version_id>/feedback", methods=["POST"])
def add_version_feedback_route(document_id: str, version_id: str) -> Response:
    """Endpoint for adding feedback to a version."""
    feedback_data = request.json
    feedback = add_version_feedback(document_id, version_id, feedback_data)
    if feedback:
        return Response(feedback.to_json(), status=201, content_type="application/json")
    else:
        return jsonify({"error": "Failed to add feedback"}), 404


@shared.route("/documents/<document_id>/versions/<version_id>/feedback", methods=["GET"])
def get_version_feedbacks_route(document_id: str, version_id: str) -> Response:
    """Endpoint for getting all feedbacks for a version."""
    feedbacks = get_version_feedbacks(document_id, version_id)
    if feedbacks is not None:
        response_data = [feedback.to_dict() for feedback in feedbacks]
        return Response(json.dumps(response_data), content_type="application/json"), 200
    else:
        return jsonify({"error": "Version not found"}), 404


@shared.route("/api/prompt-library/active", methods=["GET"])
def get_active_prompts():
    spreadsheet_id = request.args.get("spreadsheetId")
    if not spreadsheet_id:
        return jsonify({"error": "Spreadsheet ID is required."}), 400
    lesson_name = request.args.get("lessonName")
    # Preserve the existing Firestore library and surface failed reads honestly.
    try:
        return jsonify(get_active_prompt_hints(spreadsheet_id, lesson_name)), 200
    except Exception as e:
        current_app.logger.warning("Prompt library read failed: %s",type(e).__name__)
        return jsonify(error="Prompt library unavailable; no results confirmed."), 503


@shared.route("/api/prompt-library/commit-prompt", methods=["POST"])
def commit_prompt_hint_to_library():
    try:
        return jsonify(commit_prompt_hint(request.json)), 201
    except ValueError as e:
        return jsonify({"message": str(e)}), 400
    except Exception as e:
        # Saving to the shared library needs configured Firestore access. Don't let
        # its absence 500 and break the UI.
        current_app.logger.warning("Prompt library write failed: %s",type(e).__name__)
        return jsonify({"error": "Prompt library unavailable; not saved"}), 503


@shared.route("/api/prompt-library/toggle-like-prompt", methods=["POST"])
def toggle_like_prompt():
    user_id, prompt_id = request.json.get("userId"), request.json.get("promptId")
    try:
        toggle_like_prompt_hint(prompt_id, user_id)
        return jsonify({"message": "successful"}), 201
    except Exception as e:
        return jsonify({"message": str(e)}), 400


@shared.route("/api/prompt-library/update-lessons-tested", methods=["PUT"])
def update_lessons_tested():
    new_lessons, prompt_id = request.json.get("newLessons"), request.json.get(
        "promptId"
    )
    try:
        update_lessons_tested_on_prompt_hint(prompt_id, new_lessons)
        return jsonify({"message": "updated lessons"}), 201
    except Exception as e:
        return jsonify({"message": str(e)}), 400


@shared.route("/api/prompt-library/archive-prompt", methods=["PUT"])
def archive_prompt_in_library():
    prompt_id, user_id = request.json.get("promptId"), request.json.get("userId")
    if not prompt_id:
        return jsonify({"message": "promptId not provided"}), 400
    if not user_id:
        return jsonify({"message": "userId not provided"}), 400
    try:
        return jsonify(archive_prompt(prompt_id, user_id)), 201
    except Exception as e:
        return jsonify({"message": str(e)}), 400


@shared.route("/api/prompt-library/visualize-tree", methods=["GET"])
def visualize_tree():
    spreadsheet_id = request.args.get("spreadsheetId")
    try:
        return jsonify(visualize_prompt_tree(spreadsheet_id)), 200
    except Exception as e:
        return jsonify({"message": str(e)}), 400


@shared.route("/api/prompt-library/trace-prompt-origin", methods=["GET"])
def trace_promot_origin():
    prompt_id = request.args.get("promptId")
    if prompt_id is None:
        return jsonify({"message": "no promptId provided"}), 400
    try:
        response_data = trace_prompt(prompt_id)
        return jsonify(response_data), 200
    except DoesNotExist as e:
        return jsonify({"message": str(e)}), 400


@shared.route("/api/prompt-library/archive-all-admin-vfr567uhfr", methods=["POST"])
def archive_all_by_admin():
    spreadsheet_id = request.json.get("spreadsheetId")
    if not spreadsheet_id:
        return jsonify({"message": "no spreadsheetId provided"}), 400
    archive_all_prompts(spreadsheet_id)
    return jsonify({"message": "successfully archived all"}), 200


@shared.route("/api/prompt-library/archive-admin-vfr567uhfr", methods=["POST"])
def archive_by_admin():
    prompt_id = request.json.get("promptId")
    if prompt_id is None:
        return jsonify({"message": "no promptId provided"}), 400
    archive_with_admin(prompt_id)
    return jsonify({"message": "successfully archived all"}), 200


@shared.route("/api/prompt-library/fetch-all-active-vfr567uhfr", methods=["GET"])
def fetch_all_active():
    spreadsheet_id = request.args.get("spreadsheetId")
    if not spreadsheet_id:
        return jsonify({"message": "no spreadsheetId provided"}), 400
    try:
        return jsonify(get_all_active_prompts(spreadsheet_id)), 200
    except Exception as e:
        current_app.logger.warning("Prompt library read failed: %s",type(e).__name__)
        return jsonify(error="Prompt library unavailable; no results confirmed."), 503


@shared.route("/api/prompt-library/commit-scratchpad-prompt", methods=["POST"])
def commit_prompt_from_scratchpad():
    try:
        return jsonify(commit_scratchpad_prompt_hint(request.json)), 201
    except ValueError as e:
        return jsonify({"message": str(e)}), 400
    except Exception as e:
        # Saving to the shared library needs configured Firestore access. Don't let
        # its absence 500 and break the generate flow in the browser.
        current_app.logger.warning("Scratchpad write failed: %s",type(e).__name__)
        return jsonify({"error": "Prompt library unavailable; not saved"}), 503


@shared.route("/api/prompt-library/visualize-scratchpad-tree", methods=["GET"])
def visualize_scratchpad_tree():
    spreadsheet_id = request.args.get("spreadsheetId")
    try:
        return jsonify(visualise_scratchpad_prompt_tree(spreadsheet_id)), 200
    except Exception as e:
        return jsonify({"message": str(e)}), 400


def to_dict(obj): return obj.to_mongo().to_dict() if obj else None


@shared.route('/documents/<document_id>/chunks/<chunk_id>/feedback/<feedback_id>', methods=['GET','DELETE'])
def chunk_feedback_item(document_id, chunk_id, feedback_id):
    feedback=get_chunk_feedback(document_id,feedback_id)
    if not feedback or feedback.ref_id != chunk_id: raise MaterialError('Feedback not found.',404)
    if request.method=='DELETE':
        remove_chunk_feedback(document_id,feedback_id)
        return jsonify(result='Feedback removed')
    return jsonify(feedback.to_dict())

@shared.route('/documents/<document_id>/versions/<version_id>/feedback/<feedback_id>', methods=['GET','DELETE'])
def version_feedback_item(document_id, version_id, feedback_id):
    feedback=get_version_feedback(document_id,feedback_id)
    if not feedback or feedback.ref_id != version_id: raise MaterialError('Feedback not found.',404)
    if request.method=='DELETE':
        remove_version_feedback(document_id,feedback_id)
        return jsonify(result='Feedback removed')
    return jsonify(feedback.to_dict())
