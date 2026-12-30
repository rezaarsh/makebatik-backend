from flask import Blueprint, jsonify
from config import Config
from services.embedding_service import onnx_model_exists
from services.supabase_client import get_supabase, is_placeholder

health_bp = Blueprint('health', __name__)


@health_bp.get('/health')
def health_check():
    db_status = 'unknown'
    dataset_count = None
    try:
        res = get_supabase().table('dataset_batik').select('id', count='exact').limit(1).execute()
        db_status = 'connected'
        dataset_count = res.count
    except Exception as exc:
        db_status = f'error: {exc}'

    return jsonify({
        'status': 'ok',
        'supabase': db_status,
        'dataset_batik_count': dataset_count,
        'onnx_model_ready': onnx_model_exists(),
        'image_gen_provider': Config.IMAGE_GEN_PROVIDER,
        'cloudflare_configured': (
            not is_placeholder(Config.CLOUDFLARE_ACCOUNT_ID)
            and not is_placeholder(Config.CLOUDFLARE_API_TOKEN)
        ),
        'gemini_prompt_configured': (
            not is_placeholder(Config.GEMINI_API_KEY)
            and not is_placeholder(Config.GEMINI_TEXT_MODEL)
        ),
    }), 200