import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')


def _parse_origins(raw: str) -> list[str]:
    items = [o.strip() for o in raw.split(',') if o.strip()]
    return items or ['http://localhost:5173', 'http://127.0.0.1:5173']


def _resolve_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (BASE_DIR / path).resolve()


class Config:
    FLASK_ENV = os.getenv('FLASK_ENV', 'development').strip()
    PORT = int(os.getenv('PORT', '5000'))
    CORS_ORIGINS = _parse_origins(
        os.getenv('CORS_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173')
    )

    # Supabase
    SUPABASE_URL = os.getenv('SUPABASE_URL', '').strip()
    SUPABASE_SERVICE_ROLE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '').strip()
    SUPABASE_BUCKET = os.getenv('SUPABASE_BUCKET', 'make-batik-assets').strip()
    SUPABASE_ANON_KEY = os.getenv('SUPABASE_ANON_KEY', '').strip()
    
    FRONTEND_URL = os.getenv('FRONTEND_URL', 'https://makebatikk.vercel.app').strip().rstrip('/')

    # ONNX ResNet-50
    RESNET_ONNX_PATH = _resolve_path(
        os.getenv('RESNET_ONNX_PATH', 'models/resnet50_embedder.onnx')
    )

    # Gemini (opsional: teks/vision untuk baca sketsa & optimasi prompt)
    GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '').strip()
    GEMINI_TEXT_MODEL = os.getenv('GEMINI_TEXT_MODEL', '').strip()

    # Image generation provider: cloudflare | mock
    IMAGE_GEN_PROVIDER = os.getenv('IMAGE_GEN_PROVIDER', 'cloudflare').strip().lower()

    # Cloudflare Workers AI
    CLOUDFLARE_ACCOUNT_ID = os.getenv('CLOUDFLARE_ACCOUNT_ID', '').strip()
    CLOUDFLARE_API_TOKEN = os.getenv('CLOUDFLARE_API_TOKEN', '').strip()
    CLOUDFLARE_IMAGE_MODEL = os.getenv(
        'CLOUDFLARE_IMAGE_MODEL', '@cf/black-forest-labs/flux-2-klein-4b'
    ).strip()
    CLOUDFLARE_TEXT_FALLBACK_MODEL = os.getenv(
        'CLOUDFLARE_TEXT_FALLBACK_MODEL', '@cf/black-forest-labs/flux-1-schnell'
    ).strip()

    # Batasan upload & prompt (selaras dengan Frontend)
    MAX_UPLOAD_MB = int(os.getenv('MAX_UPLOAD_MB', '10'))
    MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
    ALLOWED_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
    ALLOWED_PIL_FORMATS = {'PNG', 'JPEG', 'WEBP'}
    PROMPT_MIN_LENGTH = 3
    PROMPT_MAX_LENGTH = 500