import base64
import io
import logging
import requests
from PIL import Image, ImageDraw
from config import Config
from services.supabase_client import is_placeholder

logger = logging.getLogger(__name__)


class ImageGenerationError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502, details: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.details = details


def _parse_cloudflare_image(resp: requests.Response) -> bytes:
    content_type = (resp.headers.get('Content-Type') or '').lower()
    if content_type.startswith('image/'):
        return resp.content

    payload = resp.json()
    result = payload.get('result') or {}
    b64_img = result.get('image')
    if not b64_img:
        raise ImageGenerationError(
            'Respons Cloudflare Workers AI tidak berisi data gambar.',
            status_code=502,
            details=str(payload)[:400],
        )
    if ',' in b64_img and b64_img.startswith('data:'):
        b64_img = b64_img.split(',', 1)[1]
    return base64.b64decode(b64_img)


def _extract_cf_error(resp: requests.Response) -> str:
    try:
        data = resp.json()
        errors = data.get('errors')
        if errors:
            return str(errors)[:400]
        return str(data)[:400]
    except Exception:
        return (resp.text or f'HTTP {resp.status_code}')[:400]


def _call_cloudflare_model(
    model: str,
    prompt: str,
    sketch_bytes: bytes | None = None,
) -> bytes:
    url = (
        f'https://api.cloudflare.com/client/v4/accounts/'
        f'{Config.CLOUDFLARE_ACCOUNT_ID}/ai/run/{model}'
    )
    headers = {'Authorization': f'Bearer {Config.CLOUDFLARE_API_TOKEN}'}

    if 'flux-2' in model:
        # flux-2-klein-4b mengharuskan multipart/form-data walau tanpa gambar input
        files: list[tuple[str, tuple]] = [
            ('prompt', (None, prompt)),
            ('width', (None, '1024')),
            ('height', (None, '1024')),
        ]
        if sketch_bytes:
            files.append(
                ('input_image_0', ('sketch.jpg', sketch_bytes, 'image/jpeg'))
            )
        resp = requests.post(url, headers=headers, files=files, timeout=90)
    else:
        # flux-1-schnell (text-to-image JSON)
        resp = requests.post(
            url,
            headers={**headers, 'Content-Type': 'application/json'},
            json={'prompt': prompt, 'steps': 4},
            timeout=90,
        )

    if resp.status_code == 429:
        raise ImageGenerationError(
            'Kuota harian Cloudflare Workers AI sedang terkena batas (rate limit).',
            status_code=429,
            details=_extract_cf_error(resp),
        )

    if resp.status_code >= 400:
        err_text = _extract_cf_error(resp)
        status = 400 if resp.status_code == 400 else 502
        raise ImageGenerationError(
            f'Cloudflare Workers AI gagal ({resp.status_code}) pada model {model}.',
            status_code=status,
            details=err_text,
        )

    return _parse_cloudflare_image(resp)


def _generate_cloudflare(
    prompt: str,
    sketch_bytes: bytes | None = None,
) -> dict:
    if is_placeholder(Config.CLOUDFLARE_ACCOUNT_ID) or is_placeholder(
        Config.CLOUDFLARE_API_TOKEN
    ):
        raise ImageGenerationError(
            'CLOUDFLARE_ACCOUNT_ID atau CLOUDFLARE_API_TOKEN belum diatur di backend/.env.',
            status_code=503,
        )

    primary_model = Config.CLOUDFLARE_IMAGE_MODEL
    try:
        img_bytes = _call_cloudflare_model(primary_model, prompt, sketch_bytes)
        return {'bytes': img_bytes, 'provider': 'cloudflare', 'model_used': primary_model}
    except ImageGenerationError as primary_err:
        can_fallback = (
            sketch_bytes is None
            and Config.CLOUDFLARE_TEXT_FALLBACK_MODEL
            and Config.CLOUDFLARE_TEXT_FALLBACK_MODEL != primary_model
            and primary_err.status_code != 429
            and '3030' not in (primary_err.details or '')
        )
        if not can_fallback:
            raise

        logger.warning(
            'Primary model %s gagal (%s). Mencoba fallback %s...',
            primary_model,
            primary_err.details,
            Config.CLOUDFLARE_TEXT_FALLBACK_MODEL,
        )
        img_bytes = _call_cloudflare_model(
            Config.CLOUDFLARE_TEXT_FALLBACK_MODEL, prompt, None
        )
        return {
            'bytes': img_bytes,
            'provider': 'cloudflare',
            'model_used': Config.CLOUDFLARE_TEXT_FALLBACK_MODEL,
        }


def _generate_mock(color_hex: str | None = None) -> dict:
    bg_hex = color_hex if (color_hex and color_hex.startswith('#') and len(color_hex) == 7) else '#4A2C1D'
    size = 512
    img = Image.new('RGB', (size, size), bg_hex)
    draw = ImageDraw.Draw(img)
    for y in range(0, size, 64):
        for x in range(0, size, 64):
            draw.ellipse([x + 6, y + 6, x + 58, y + 58], outline='#E8C99B', width=3)
            draw.ellipse([x + 22, y + 22, x + 42, y + 42], fill='#D19C50')
    draw.rectangle([16, size - 60, size - 16, size - 16], fill='#1E140E')
    draw.text((28, size - 44), 'MOCK MODE - Make Batik Preview', fill='#F6E7CF')
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=88)
    return {'bytes': buf.getvalue(), 'provider': 'mock', 'model_used': 'mock-pattern'}


def generate_batik_image(
    prompt: str,
    sketch_bytes: bytes | None = None,
    color_hex: str | None = None,
) -> dict:
    provider = Config.IMAGE_GEN_PROVIDER
    if provider == 'mock':
        return _generate_mock(color_hex=color_hex)
    if provider == 'cloudflare':
        return _generate_cloudflare(prompt=prompt, sketch_bytes=sketch_bytes)
    raise ImageGenerationError(
        f'IMAGE_GEN_PROVIDER "{provider}" tidak dikenali. Gunakan "cloudflare" atau "mock".',
        status_code=500,
    )