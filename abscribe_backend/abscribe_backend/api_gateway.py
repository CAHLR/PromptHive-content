"""Instructor-session gateway to the existing IAM-only streaming Lambda API."""
import os
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from flask import Blueprint, Response, current_app, g, jsonify, request, stream_with_context

from .course_materials_api import authorize
from .services.course_materials import MaterialError
from .services.course_materials_auth import audit_author_request

READS = {'/health', '/chatGPT/models', '/api/google-sheets/data',
         '/api/google-sheets/titles', '/api/google-sheets/file-name'}
WRITES = {'/chatGPT/chat', '/chatGPT/json', '/api/google-sheets/append',
          '/api/google-sheets/create', '/api/google-sheets/delete-rows', '/api/google-sheets/update-columns'}
JOB = re.compile(r'^/api/jobs/difficulty/[0-9a-f]{32}$')


def target(value):
    url = urlsplit(value)
    match = re.fullmatch(r'[a-z0-9]+\.lambda-url\.(us-west-[12])\.on\.aws', url.hostname or '')
    if not match or url.scheme != 'https' or url.path not in ('', '/') or url.query or url.fragment or url.username or url.password or url.port:
        raise ValueError('PROMPTHIVE_SHORT_API_URL must be a US-west HTTPS Lambda Function URL origin')
    return url.geturl().rstrip('/'), match[1]


def signed_request(url, region, method, body, headers):
    import boto3
    import requests
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    credentials = boto3.Session().get_credentials()
    if credentials is None: raise ValueError('AWS instance credentials are unavailable')
    outgoing = AWSRequest(method=method, url=url, data=body, headers=headers)
    SigV4Auth(credentials.get_frozen_credentials(), 'lambda', region).add_auth(outgoing)
    # Do not retry billed model requests or follow redirects with signed credentials.
    return requests.request(method, url, data=body, headers=dict(outgoing.headers),
                            stream=True, allow_redirects=False, timeout=(5, 110))


def blueprint(sender=None):
    bp = Blueprint('authenticated_api_gateway', __name__, url_prefix='/aws-api')
    bp.after_request(audit_author_request)

    @bp.before_request
    def authorize_authoring():
        authorize(allow_author=True)

    @bp.errorhandler(MaterialError)
    def expected(error): return jsonify(error=str(error)), error.status

    @bp.route('/<path:path>', methods=['GET', 'POST'])
    def forward(path):
        path = '/' + path
        permitted = (request.method == 'GET' and path in READS or
                     request.method == 'POST' and path in WRITES or
                     bool(JOB.fullmatch(path)))
        if not permitted: return jsonify(error='This API route is not supported.'), 404
        if request.content_length and request.content_length > 5 * 1024 * 1024:
            return jsonify(error='Request exceeds 5 MB.'), 413
        if request.method == 'POST' and not request.is_json:
            return jsonify(error='Use application/json.'), 415
        configured = os.environ.get('PROMPTHIVE_SHORT_API_URL')
        if not configured:
            return jsonify(error='PROMPTHIVE_SHORT_API_URL is not configured on the server.'), 503
        try:
            base, region = target(configured)
            url = base + path
            if request.query_string:
                # Lambda verifies the signature against an RFC 3986 query.
                # Browser encodeURIComponent leaves characters such as () unescaped.
                pairs = parse_qsl(request.query_string.decode('ascii'), keep_blank_values=True)
                url += '?' + urlencode(pairs, quote_via=quote)
            headers = {'Accept': request.headers.get('Accept', 'application/json'),
                       'X-PromptHive-Actor': g.material_user}
            if getattr(g, 'author_session_id', None):
                headers['X-PromptHive-Session-Id'] = g.author_session_id
            body = request.get_data() if request.method == 'POST' else None
            if body is not None and len(body) > 5 * 1024 * 1024:
                return jsonify(error='Request exceeds 5 MB.'), 413
            if body is not None: headers['Content-Type'] = 'application/json'
            upstream = (sender or signed_request)(url, region, request.method, body, headers)
            if 300 <= upstream.status_code < 400:
                upstream.close()
                return jsonify(error='Unexpected AWS API redirect.'), 502
            response_headers = {'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no',
                                'X-Content-Type-Options': 'nosniff'}
            for name in ('Content-Type', 'X-PromptHive-Event-Log'):
                if name in upstream.headers: response_headers[name] = upstream.headers[name]

            def chunks():
                try:
                    # Function URLs use chunked transfer for streaming; do not buffer SSE.
                    yield from upstream.iter_content(chunk_size=None)
                finally: upstream.close()
            return Response(stream_with_context(chunks()), status=upstream.status_code, headers=response_headers)
        except Exception as exc:
            current_app.logger.warning('AWS gateway request failed (%s)', type(exc).__name__)
            return jsonify(error='AWS API connection failed. Check server configuration and invoke permissions.'), 502
    return bp
