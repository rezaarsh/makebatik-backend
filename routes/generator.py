import uuid
from flask import Blueprint, g, jsonify, request
from config import Config
from services.embedding_service import (
    ImageValidationError,
    image_to_jpeg_bytes,
    load_image_from_bytes,
    validate_and_load_upload,
)
from services.image_gen_service import ImageGenerationError, generate_batik_image
from services.prompt_service import build_optimized_prompt
from services.supabase_client import (
    delete_storage_file,
    get_supabase,
    is_valid_uuid,
    upload_bytes,
)
from utils.auth import require_auth

generator_bp = Blueprint('generator', __name__)


def _build_design_title(row: dict) -> str:
    style = (row.get('style') or '').strip()
    theme = (row.get('theme') or '').strip()
    prompt = (row.get('prompt') or '').strip()
    if style and theme:
        return f'{style} - {theme}'
    if prompt:
        return prompt[:48] + ('...' if len(prompt) > 48 else '')
    return 'Motif Batik Generasi AI'


def serialize_design(row: dict) -> dict:
    return {
        'id': row['id'],
        'title': _build_design_title(row),
        'input_mode': row.get('input_mode'),
        'sketch_url': row.get('sketch_url'),
        'prompt': row.get('prompt'),
        'optimized_prompt': row.get('optimized_prompt'),
        'style': row.get('style'),
        'theme': row.get('theme'),
        'complexity': row.get('complexity'),
        'color_hex': row.get('color_hex'),
        'image_url': row.get('image_url'),
        'is_saved': bool(row.get('is_saved', False)),
        'is_favorite': bool(row.get('is_favorite', False)),
        'created_at': row.get('created_at'),
    }


def _update_design_flag(design_id: str, field: str, user_id: str):
    if not is_valid_uuid(design_id):
        return jsonify({'error': 'ID desain tidak valid.'}), 400

    sb = get_supabase()
    res = (
        sb.table('generated_motifs')
        .select('*')
        .eq('id', design_id)
        .eq('user_id', user_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({'error': 'Desain tidak ditemukan.'}), 404

    current = res.data[0]
    body = request.get_json(silent=True) or {}
    new_val = bool(body[field]) if field in body else not bool(current.get(field))

    updated = (
        sb.table('generated_motifs')
        .update({field: new_val})
        .eq('id', design_id)
        .eq('user_id', user_id)
        .execute()
    )
    if not updated.data:
        return jsonify({'error': 'Desain tidak ditemukan.'}), 404
    return jsonify({'data': serialize_design(updated.data[0])}), 200


@generator_bp.post('/generate')
@require_auth
def generate_motif():
    if request.is_json:
        form = request.get_json(silent=True) or {}
        sketch_file = None
    else:
        form = request.form
        sketch_file = request.files.get('sketch') or request.files.get('file')

    input_mode = str(form.get('input_mode', 'idea')).strip().lower()
    if input_mode not in {'sketch', 'idea'}:
        return jsonify({'error': 'input_mode harus "sketch" atau "idea".'}), 400

    prompt = str(form.get('prompt', '')).strip()
    style = str(form.get('style', '')).strip()
    theme = str(form.get('theme', '')).strip()
    complexity = str(form.get('complexity', 'Sedang')).strip() or 'Sedang'
    color_hex = str(form.get('color_hex', '')).strip().upper()

    if input_mode == 'idea':
        if len(prompt) < Config.PROMPT_MIN_LENGTH:
            return jsonify(
                {'error': f'Prompt minimal {Config.PROMPT_MIN_LENGTH} karakter.'}
            ), 400
        if len(prompt) > Config.PROMPT_MAX_LENGTH:
            return jsonify(
                {'error': f'Prompt maksimal {Config.PROMPT_MAX_LENGTH} karakter.'}
            ), 400
    else:
        if len(prompt) > Config.PROMPT_MAX_LENGTH:
            return jsonify(
                {'error': f'Prompt maksimal {Config.PROMPT_MAX_LENGTH} karakter.'}
            ), 400
        if sketch_file is None or not sketch_file.filename:
            return jsonify(
                {'error': 'Unggah file sketsa (PNG, JPG, atau WEBP) terlebih dahulu.'}
            ), 400

    sketch_storage_bytes = None
    sketch_model_bytes = None
    if input_mode == 'sketch' and sketch_file is not None:
        try:
            sketch_img, _ = validate_and_load_upload(sketch_file)
            sketch_storage_bytes = image_to_jpeg_bytes(sketch_img, max_side=1024, quality=85)
            # Kecilkan dimensi input Cloudflare agar hemat neurons (~0.26 MP)
            sketch_model_bytes = image_to_jpeg_bytes(sketch_img, max_side=512, quality=85)
        except ImageValidationError as exc:
            return jsonify({'error': str(exc)}), exc.status_code

    prompt_result = build_optimized_prompt(
        input_mode=input_mode,
        user_prompt=prompt,
        style=style,
        theme=theme,
        complexity=complexity,
        color_hex=color_hex,
        sketch_bytes=sketch_model_bytes,
    )
    optimized_prompt = prompt_result['optimized_prompt']

    try:
        gen_result = generate_batik_image(
            prompt=optimized_prompt,
            sketch_bytes=sketch_model_bytes,
            color_hex=color_hex,
        )
        gen_img = load_image_from_bytes(gen_result['bytes'], filename='generated.jpg')
        gen_jpeg_bytes = image_to_jpeg_bytes(gen_img, max_side=1024, quality=90)
    except ImageGenerationError as exc:
        return jsonify({'error': str(exc), 'details': exc.details}), exc.status_code
    except ImageValidationError as exc:
        return jsonify({'error': f'Output gambar tidak valid: {exc}'}), 502

    record_id = str(uuid.uuid4())
    sketch_path = None
    sketch_url = None
    gen_path = f'generated/{record_id}.jpg'

    try:
        if sketch_storage_bytes:
            sketch_path = f'sketches/{record_id}.jpg'
            sketch_url = upload_bytes(sketch_path, sketch_storage_bytes, 'image/jpeg')

        gen_url = upload_bytes(gen_path, gen_jpeg_bytes, 'image/jpeg')

        inserted = (
            get_supabase()
            .table('generated_motifs')
            .insert({
                'id': record_id,
                'user_id': g.user['id'],
                'input_mode': input_mode,
                'sketch_url': sketch_url,
                'prompt': prompt or None,
                'optimized_prompt': optimized_prompt,
                'style': style or None,
                'theme': theme or None,
                'complexity': complexity or None,
                'color_hex': color_hex or None,
                'image_url': gen_url,
                'storage_path': gen_path,
                'is_saved': False,
                'is_favorite': False,
            })
            .execute()
        )
    except Exception as exc:
        delete_storage_file(sketch_path)
        delete_storage_file(gen_path)
        return jsonify({'error': f'Gagal menyimpan hasil generasi: {exc}'}), 500

    data = serialize_design(inserted.data[0])
    data['prompt_source'] = prompt_result['prompt_source']
    data['provider'] = gen_result['provider']
    data['model_used'] = gen_result['model_used']
    return jsonify({'data': data}), 201


@generator_bp.get('/designs/<design_id>')
@require_auth
def get_design(design_id: str):
    if not is_valid_uuid(design_id):
        return jsonify({'error': 'ID desain tidak valid.'}), 400

    res = (
        get_supabase()
        .table('generated_motifs')
        .select('*')
        .eq('id', design_id)
        .eq('user_id', g.user['id'])
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({'error': 'Desain tidak ditemukan.'}), 404
    return jsonify({'data': serialize_design(res.data[0])}), 200


@generator_bp.patch('/designs/<design_id>/save')
@require_auth
def save_design(design_id: str):
    return _update_design_flag(design_id, 'is_saved', g.user['id'])


@generator_bp.patch('/designs/<design_id>/favorite')
@require_auth
def favorite_design(design_id: str):
    return _update_design_flag(design_id, 'is_favorite', g.user['id'])