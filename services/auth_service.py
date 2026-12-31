import re
from urllib.parse import quote
import requests
from config import Config

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
MIN_PASSWORD_LENGTH = 8
HTTP_TIMEOUT = 20


class AuthServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = 'AUTH_ERROR'):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def _supabase_url() -> str:
    return Config.SUPABASE_URL.rstrip('/')


def _anon_headers(access_token: str | None = None) -> dict[str, str]:
    if not Config.SUPABASE_ANON_KEY:
        raise AuthServiceError(
            'SUPABASE_ANON_KEY belum diatur di server.',
            status_code=500,
            code='AUTH_CONFIG_MISSING',
        )
    headers = {
        'apikey': Config.SUPABASE_ANON_KEY,
        'Content-Type': 'application/json',
    }
    if access_token:
        headers['Authorization'] = f'Bearer {access_token}'
    return headers


def _service_headers() -> dict[str, str]:
    return {
        'apikey': Config.SUPABASE_SERVICE_ROLE_KEY,
        'Authorization': f'Bearer {Config.SUPABASE_SERVICE_ROLE_KEY}',
        'Content-Type': 'application/json',
    }


def _safe_json(resp: requests.Response) -> dict:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _build_redirect_url(requested_redirect: str | None = None) -> str:
    default_url = f'{Config.FRONTEND_URL}/auth/callback'
    if not requested_redirect:
        return default_url

    candidate = requested_redirect.strip()
    allowed_origins = set(Config.CORS_ORIGINS) | {Config.FRONTEND_URL}
    for origin in allowed_origins:
        clean_origin = origin.rstrip('/')
        if candidate.startswith(clean_origin + '/'):
            return candidate
    return default_url


def _extract_error_info(data: dict) -> tuple[str, str]:
    code = str(data.get('error_code') or data.get('code') or '').lower()
    msg = str(
        data.get('msg')
        or data.get('error_description')
        or data.get('message')
        or data.get('error')
        or 'Permintaan autentikasi gagal.'
    )
    return code, msg


def _get_profile(user_id: str) -> dict | None:
    if not Config.SUPABASE_SERVICE_ROLE_KEY:
        return None
    url = f'{_supabase_url()}/rest/v1/profiles'
    resp = requests.get(
        url,
        headers=_service_headers(),
        params={
            'id': f'eq.{user_id}',
            'select': 'id,full_name,role,created_at',
            'limit': '1',
        },
        timeout=HTTP_TIMEOUT,
    )
    if resp.status_code != 200:
        return None
    rows = resp.json()
    return rows[0] if isinstance(rows, list) and rows else None


def _format_user(auth_user: dict, profile: dict | None = None) -> dict:
    meta = auth_user.get('user_metadata') or {}
    return {
        'id': auth_user.get('id'),
        'email': auth_user.get('email'),
        'full_name': (profile or {}).get('full_name') or meta.get('full_name') or '',
        'role': (profile or {}).get('role') or 'user',
        'email_confirmed_at': auth_user.get('email_confirmed_at') or auth_user.get('confirmed_at'),
        'created_at': (profile or {}).get('created_at') or auth_user.get('created_at'),
    }


def register_user(
    full_name: str,
    email: str,
    password: str,
    redirect_to: str | None = None,
) -> dict:
    full_name = (full_name or '').strip()
    email = (email or '').strip().lower()

    if len(full_name) < 2:
        raise AuthServiceError('Nama lengkap minimal 2 karakter.', 400, 'INVALID_NAME')
    if not EMAIL_RE.match(email):
        raise AuthServiceError('Format email tidak valid.', 400, 'INVALID_EMAIL')
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise AuthServiceError(
            f'Password minimal {MIN_PASSWORD_LENGTH} karakter.',
            400,
            'WEAK_PASSWORD',
        )

    callback_url = _build_redirect_url(redirect_to)
    url = f'{_supabase_url()}/auth/v1/signup?redirect_to={quote(callback_url, safe="")}'
    resp = requests.post(
        url,
        headers=_anon_headers(),
        json={
            'email': email,
            'password': password,
            'data': {'full_name': full_name},
        },
        timeout=HTTP_TIMEOUT,
    )
    data = _safe_json(resp)

    if resp.status_code not in (200, 201):
        code, msg = _extract_error_info(data)
        if 'already' in msg.lower() or code == 'user_already_exists':
            raise AuthServiceError('Email sudah terdaftar. Silakan login.', 409, 'EMAIL_EXISTS')
        raise AuthServiceError(msg, 400 if resp.status_code < 500 else 502, code.upper() or 'REGISTER_FAILED')

    user_obj = data.get('user') if isinstance(data.get('user'), dict) else data

    # Saat Confirm Email aktif, Supabase mengembalikan identities: [] untuk email yang sudah terdaftar
    identities = user_obj.get('identities')
    if isinstance(identities, list) and len(identities) == 0:
        raise AuthServiceError(
            'Email sudah terdaftar. Silakan login atau cek email konfirmasi Anda.',
            409,
            'EMAIL_EXISTS',
        )

    return {
        'user': {
            'id': user_obj.get('id'),
            'email': user_obj.get('email', email),
            'full_name': full_name,
            'role': 'user',
        },
        'email_confirmation_required': True,
        'message': 'Pendaftaran berhasil. Silakan klik link konfirmasi di email Anda sebelum login.',
    }


def login_user(email: str, password: str) -> dict:
    email = (email or '').strip().lower()
    if not EMAIL_RE.match(email) or not password:
        raise AuthServiceError('Email dan password wajib diisi.', 400, 'INVALID_CREDENTIALS')

    url = f'{_supabase_url()}/auth/v1/token?grant_type=password'
    resp = requests.post(
        url,
        headers=_anon_headers(),
        json={'email': email, 'password': password},
        timeout=HTTP_TIMEOUT,
    )
    data = _safe_json(resp)

    if resp.status_code != 200:
        code, msg = _extract_error_info(data)
        if code == 'email_not_confirmed' or 'not confirmed' in msg.lower():
            raise AuthServiceError(
                'Email belum dikonfirmasi. Silakan klik link verifikasi di email Anda.',
                403,
                'EMAIL_NOT_CONFIRMED',
            )
        if code == 'invalid_credentials' or 'invalid login credentials' in msg.lower():
            raise AuthServiceError('Email atau password salah.', 401, 'INVALID_CREDENTIALS')
        raise AuthServiceError(msg, 401 if resp.status_code < 500 else 502, code.upper() or 'LOGIN_FAILED')

    auth_user = data.get('user') or {}
    profile = _get_profile(auth_user['id']) if auth_user.get('id') else None

    return {
        'access_token': data.get('access_token'),
        'refresh_token': data.get('refresh_token'),
        'token_type': data.get('token_type', 'bearer'),
        'expires_in': data.get('expires_in'),
        'expires_at': data.get('expires_at'),
        'user': _format_user(auth_user, profile),
    }


def resend_confirmation_email(email: str, redirect_to: str | None = None) -> dict:
    email = (email or '').strip().lower()
    if not EMAIL_RE.match(email):
        raise AuthServiceError('Format email tidak valid.', 400, 'INVALID_EMAIL')

    callback_url = _build_redirect_url(redirect_to)
    url = f'{_supabase_url()}/auth/v1/resend?redirect_to={quote(callback_url, safe="")}'
    resp = requests.post(
        url,
        headers=_anon_headers(),
        json={'type': 'signup', 'email': email},
        timeout=HTTP_TIMEOUT,
    )
    if resp.status_code not in (200, 204):
        data = _safe_json(resp)
        code, msg = _extract_error_info(data)
        raise AuthServiceError(msg, 429 if resp.status_code == 429 else 400, code.upper() or 'RESEND_FAILED')

    return {
        'message': 'Jika email terdaftar dan belum dikonfirmasi, link verifikasi baru telah dikirim.',
    }


def refresh_session(refresh_token: str) -> dict:
    refresh_token = (refresh_token or '').strip()
    if not refresh_token:
        raise AuthServiceError('Refresh token wajib diisi.', 400, 'MISSING_REFRESH_TOKEN')

    url = f'{_supabase_url()}/auth/v1/token?grant_type=refresh_token'
    resp = requests.post(
        url,
        headers=_anon_headers(),
        json={'refresh_token': refresh_token},
        timeout=HTTP_TIMEOUT,
    )
    data = _safe_json(resp)

    if resp.status_code != 200:
        raise AuthServiceError(
            'Sesi telah berakhir. Silakan login kembali.',
            401,
            'INVALID_REFRESH_TOKEN',
        )

    auth_user = data.get('user') or {}
    profile = _get_profile(auth_user['id']) if auth_user.get('id') else None

    return {
        'access_token': data.get('access_token'),
        'refresh_token': data.get('refresh_token'),
        'token_type': data.get('token_type', 'bearer'),
        'expires_in': data.get('expires_in'),
        'expires_at': data.get('expires_at'),
        'user': _format_user(auth_user, profile),
    }


def get_user_from_token(access_token: str) -> dict:
    url = f'{_supabase_url()}/auth/v1/user'
    resp = requests.get(
        url,
        headers=_anon_headers(access_token),
        timeout=HTTP_TIMEOUT,
    )
    if resp.status_code != 200:
        raise AuthServiceError(
            'Token tidak valid atau sudah kedaluwarsa.',
            401,
            'INVALID_TOKEN',
        )
    auth_user = _safe_json(resp)
    if not auth_user.get('id'):
        raise AuthServiceError('Token tidak valid.', 401, 'INVALID_TOKEN')

    profile = _get_profile(auth_user['id'])
    return _format_user(auth_user, profile)


def logout_user(access_token: str) -> None:
    url = f'{_supabase_url()}/auth/v1/logout'
    resp = requests.post(
        url,
        headers=_anon_headers(access_token),
        timeout=HTTP_TIMEOUT,
    )
    if resp.status_code not in (200, 204):
        raise AuthServiceError('Gagal keluar dari sesi.', 400, 'LOGOUT_FAILED')