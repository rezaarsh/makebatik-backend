from flask import Blueprint, g, jsonify, request
from services.auth_service import (
    AuthServiceError,
    login_user,
    logout_user,
    refresh_session,
    register_user,
    resend_confirmation_email,
)
from utils.auth import require_auth

auth_bp = Blueprint('auth', __name__, url_prefix='/api/auth')


@auth_bp.post('/register')
def register():
    body = request.get_json(silent=True) or {}
    try:
        result = register_user(
            full_name=body.get('full_name', ''),
            email=body.get('email', ''),
            password=body.get('password', ''),
            redirect_to=body.get('redirect_to'),
        )
        return jsonify({'data': result}), 201
    except AuthServiceError as exc:
        return jsonify({'error': exc.message, 'code': exc.code}), exc.status_code


@auth_bp.post('/login')
def login():
    body = request.get_json(silent=True) or {}
    try:
        result = login_user(
            email=body.get('email', ''),
            password=body.get('password', ''),
        )
        return jsonify({'data': result}), 200
    except AuthServiceError as exc:
        return jsonify({'error': exc.message, 'code': exc.code}), exc.status_code


@auth_bp.post('/resend-verification')
def resend_verification():
    body = request.get_json(silent=True) or {}
    try:
        result = resend_confirmation_email(
            email=body.get('email', ''),
            redirect_to=body.get('redirect_to'),
        )
        return jsonify({'data': result}), 200
    except AuthServiceError as exc:
        return jsonify({'error': exc.message, 'code': exc.code}), exc.status_code


@auth_bp.post('/refresh')
def refresh():
    body = request.get_json(silent=True) or {}
    try:
        result = refresh_session(refresh_token=body.get('refresh_token', ''))
        return jsonify({'data': result}), 200
    except AuthServiceError as exc:
        return jsonify({'error': exc.message, 'code': exc.code}), exc.status_code


@auth_bp.get('/me')
@require_auth
def me():
    return jsonify({'data': {'user': g.user}}), 200


@auth_bp.post('/logout')
@require_auth
def logout():
    try:
        logout_user(g.access_token)
        return jsonify({'data': {'message': 'Berhasil logout.'}}), 200
    except AuthServiceError as exc:
        return jsonify({'error': exc.message, 'code': exc.code}), exc.status_code