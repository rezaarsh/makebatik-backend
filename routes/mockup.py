import uuid
from flask import Blueprint, g, jsonify, request
from services.embedding_service import (
    ImageValidationError,
    image_to_jpeg_bytes,
    validate_and_load_upload,
)
from services.supabase_client import (
    delete_storage_file,
    get_supabase,
    is_valid_uuid,
    upload_bytes,
)
from utils.auth import require_auth

mockup_bp = Blueprint('mockup', __name__)


def _update_mockup_flag(session_id: str, field: str, user_id: str):
    if not is_valid_uuid(session_id):
        return jsonify({'error': 'ID sesi mockup tidak valid.'}), 400

    sb = get_supabase()
    res = (
        sb.table('mockup_sessions')
        .select('*')
        .eq('id', session_id)
        .eq('user_id', user_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({'error': 'Sesi mockup tidak ditemukan.'}), 404

    current = res.data[0]
    body = request.get_json(silent=True) or {}
    new_val = bool(body[field]) if field in body else not bool(current.get(field))

    updated = (
        sb.table('mockup_sessions')
        .update({field: new_val})
        .eq('id', session_id)
        .eq('user_id', user_id)
        .execute()
    )
    if not updated.data:
        return jsonify({'error': 'Sesi mockup tidak ditemukan.'}), 404
    return jsonify({'data': updated.data[0]}), 200


@mockup_bp.get('/mockup/models')
@mockup_bp.get('/models-3d')
@require_auth
def list_3d_models():
    res = (
        get_supabase()
        .table('mockup_3d_models')
        .select('id, name, category, glb_url, preview_url, is_active, created_at')
        .eq('is_active', True)
        .order('created_at', desc=True)
        .execute()
    )
    return jsonify({'data': res.data or []}), 200


@mockup_bp.post('/mockup')
@require_auth
def create_mockup_session():
    if request.is_json:
        form = request.get_json(silent=True) or {}
        motif_file = None
        result_file = None
    else:
        form = request.form
        motif_file = request.files.get('motif') or request.files.get('file')
        result_file = request.files.get('result_image')

    model_3d_id = str(form.get('model_3d_id', '')).strip() or None
    source_motif_id = str(form.get('source_motif_id', '')).strip() or None
    motif_url = str(form.get('motif_url', '')).strip() or None

    if model_3d_id and not is_valid_uuid(model_3d_id):
        return jsonify({'error': 'model_3d_id tidak valid.'}), 400
    if source_motif_id and not is_valid_uuid(source_motif_id):
        return jsonify({'error': 'source_motif_id tidak valid.'}), 400

    sb = get_supabase()
    if source_motif_id and not motif_url:
        design_res = (
            sb.table('generated_motifs')
            .select('image_url')
            .eq('id', source_motif_id)
            .eq('user_id', g.user['id'])
            .limit(1)
            .execute()
        )
        if not design_res.data:
            return jsonify({'error': 'Desain sumber tidak ditemukan.'}), 404
        motif_url = design_res.data[0]['image_url']

    session_id = str(uuid.uuid4())
    uploaded_paths: list[str] = []
    result_image_url = None

    try:
        if motif_file is not None and motif_file.filename:
            motif_img, _ = validate_and_load_upload(motif_file)
            motif_bytes = image_to_jpeg_bytes(motif_img, max_side=1024, quality=90)
            path = f'mockups/textures/{session_id}.jpg'
            motif_url = upload_bytes(path, motif_bytes, 'image/jpeg')
            uploaded_paths.append(path)

        if not motif_url:
            return jsonify(
                {'error': 'Wajib kirim file motif, source_motif_id, atau motif_url.'}
            ), 400

        if result_file is not None and result_file.filename:
            res_img, _ = validate_and_load_upload(result_file)
            res_bytes = image_to_jpeg_bytes(res_img, max_side=1024, quality=90)
            path = f'mockups/renders/{session_id}.jpg'
            result_image_url = upload_bytes(path, res_bytes, 'image/jpeg')
            uploaded_paths.append(path)

        inserted = (
            sb.table('mockup_sessions')
            .insert({
                'id': session_id,
                'user_id': g.user['id'],
                'model_3d_id': model_3d_id,
                'source_motif_id': source_motif_id,
                'motif_url': motif_url,
                'result_image_url': result_image_url,
                'is_saved': False,
                'is_favorite': False,
            })
            .execute()
        )
    except ImageValidationError as exc:
        for p in uploaded_paths:
            delete_storage_file(p)
        return jsonify({'error': str(exc)}), exc.status_code
    except Exception as exc:
        for p in uploaded_paths:
            delete_storage_file(p)
        return jsonify({'error': f'Gagal menyimpan sesi mockup: {exc}'}), 500

    return jsonify({'data': inserted.data[0]}), 201


@mockup_bp.patch('/mockup/<session_id>/save')
@require_auth
def save_mockup(session_id: str):
    return _update_mockup_flag(session_id, 'is_saved', g.user['id'])


@mockup_bp.patch('/mockup/<session_id>/favorite')
@require_auth
def favorite_mockup(session_id: str):
    return _update_mockup_flag(session_id, 'is_favorite', g.user['id'])