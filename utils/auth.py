from functools import wraps
from flask import g, jsonify, request
from services.auth_service import AuthServiceError, get_user_from_token


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get('Authorization', '').strip()
        if not auth_header.startswith('Bearer '):
            return jsonify({
                'error': 'Token autentikasi diperlukan. Silakan login terlebih dahulu.',
                'code': 'UNAUTHORIZED',
            }), 401

        token = auth_header.removeprefix('Bearer ').strip()
        if not token:
            return jsonify({
                'error': 'Token autentikasi kosong.',
                'code': 'UNAUTHORIZED',
            }), 401

        try:
            user = get_user_from_token(token)
        except AuthServiceError as exc:
            return jsonify({'error': exc.message, 'code': exc.code}), exc.status_code

        g.user = user
        g.access_token = token
        return fn(*args, **kwargs)

    return wrapper