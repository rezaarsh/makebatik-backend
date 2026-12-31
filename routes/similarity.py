import uuid
from flask import Blueprint, g, jsonify, request
from services.embedding_service import (
    ImageValidationError,
    extract_embedding,
    image_to_jpeg_bytes,
    load_image_from_bytes,
    to_pgvector_str,
    validate_and_load_upload,
)
from services.supabase_client import (
    delete_storage_file,
    fetch_bytes_from_url,
    get_supabase,
    is_valid_uuid,
    upload_bytes,
)
from utils.auth import require_auth

similarity_bp = Blueprint('similarity', __name__)


@similarity_bp.post('/similarity')
@require_auth
def check_similarity():
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        uploaded_file = None
    else:
        payload = request.form
        uploaded_file = request.files.get('image') or request.files.get('file')

    check_mode = str(payload.get('check_mode', 'whole')).strip().lower()
    if check_mode not in {'whole', 'part'}:
        return jsonify({'error': 'check_mode harus "whole" atau "part".'}), 400

    try:
        top_k = max(1, min(8, int(payload.get('top_k', 4))))
    except (ValueError, TypeError):
        return jsonify({'error': 'top_k harus berupa angka 1-8.'}), 400

    design_id = str(payload.get('design_id', '')).strip() or None
    sb = get_supabase()

    source_type = 'upload'
    source_motif_id = None
    query_storage_path = None
    query_image_url = None
    query_img = None

    if uploaded_file is not None and uploaded_file.filename:
        try:
            query_img, _ = validate_and_load_upload(uploaded_file)
        except ImageValidationError as exc:
            return jsonify({'error': str(exc)}), exc.status_code
    elif design_id:
        if not is_valid_uuid(design_id):
            return jsonify({'error': 'design_id tidak valid.'}), 400
        design_res = (
            sb.table('generated_motifs')
            .select('id, image_url')
            .eq('id', design_id)
            .eq('user_id', g.user['id'])
            .limit(1)
            .execute()
        )
        if not design_res.data:
            return jsonify({'error': 'Desain sumber tidak ditemukan.'}), 404
        source_type = 'design'
        source_motif_id = design_res.data[0]['id']
        query_image_url = design_res.data[0]['image_url']
        try:
            raw_bytes = fetch_bytes_from_url(query_image_url)
            query_img = load_image_from_bytes(raw_bytes, filename='design.jpg')
        except Exception as exc:
            return jsonify({'error': f'Gagal memuat gambar desain: {exc}'}), 502
    else:
        return jsonify(
            {'error': 'Unggah gambar (PNG, JPG, atau WEBP) atau kirim design_id.'}
        ), 400

    try:
        vec = extract_embedding(query_img)
    except FileNotFoundError as exc:
        return jsonify({'error': str(exc)}), 503
    except Exception as exc:
        return jsonify({'error': f'Gagal mengekstrak fitur gambar: {exc}'}), 500

    rpc_res = sb.rpc(
        'match_batik_motifs',
        {
            'query_embedding': to_pgvector_str(vec),
            'match_count': top_k,
        },
    ).execute()
    raw_matches = rpc_res.data or []

    check_id = str(uuid.uuid4())
    try:
        if source_type == 'upload':
            query_jpeg = image_to_jpeg_bytes(query_img, max_side=768, quality=85)
            query_storage_path = f'queries/{check_id}.jpg'
            query_image_url = upload_bytes(query_storage_path, query_jpeg, 'image/jpeg')

        top_score = float(raw_matches[0]['similarity_percent']) if raw_matches else 0.0

        sb.table('similarity_checks').insert({
            'id': check_id,
            'user_id': g.user['id'],
            'source_type': source_type,
            'source_motif_id': source_motif_id,
            'query_image_url': query_image_url,
            'storage_path': query_storage_path,
            'check_mode': check_mode,
            'top_score': top_score,
        }).execute()

        results_payload = []
        matches_out = []
        for rank, row in enumerate(raw_matches, start=1):
            pct = float(row['similarity_percent'])
            results_payload.append({
                'check_id': check_id,
                'motif_id': row['id'],
                'similarity_percent': pct,
                'rank': rank,
            })
            matches_out.append({
                'rank': rank,
                'motif_id': row['id'],
                'name': row['name'],
                'origin': row['origin'],
                'category': row['category'],
                'description': row.get('description'),
                'image_url': row['image_url'],
                'similarity_percent': pct,
            })

        if results_payload:
            sb.table('similarity_results').insert(results_payload).execute()
    except Exception as exc:
        delete_storage_file(query_storage_path)
        return jsonify({'error': f'Gagal menyimpan hasil analisis: {exc}'}), 500

    return jsonify({
        'data': {
            'check_id': check_id,
            'source_type': source_type,
            'source_motif_id': source_motif_id,
            'query_image_url': query_image_url,
            'check_mode': check_mode,
            'top_score': top_score,
            'matches': matches_out,
        }
    }), 201


@similarity_bp.get('/similarity/<check_id>')
@require_auth
def get_similarity_detail(check_id: str):
    if not is_valid_uuid(check_id):
        return jsonify({'error': 'check_id tidak valid.'}), 400

    sb = get_supabase()
    check_res = (
        sb.table('similarity_checks')
        .select('*')
        .eq('id', check_id)
        .eq('user_id', g.user['id'])
        .limit(1)
        .execute()
    )
    if not check_res.data:
        return jsonify({'error': 'Riwayat pemeriksaan tidak ditemukan.'}), 404

    items_res = (
        sb.table('similarity_results')
        .select('rank, similarity_percent, motif_id, dataset_batik(id, name, origin, category, description, image_url)')
        .eq('check_id', check_id)
        .order('rank')
        .execute()
    )

    matches = []
    for row in items_res.data or []:
        motif = row.get('dataset_batik') or {}
        matches.append({
            'rank': row['rank'],
            'motif_id': row['motif_id'],
            'name': motif.get('name'),
            'origin': motif.get('origin'),
            'category': motif.get('category'),
            'description': motif.get('description'),
            'image_url': motif.get('image_url'),
            'similarity_percent': float(row['similarity_percent']),
        })

    head = check_res.data[0]
    return jsonify({
        'data': {
            'check_id': head['id'],
            'source_type': head['source_type'],
            'source_motif_id': head.get('source_motif_id'),
            'query_image_url': head['query_image_url'],
            'check_mode': head['check_mode'],
            'top_score': float(head['top_score']) if head.get('top_score') is not None else 0.0,
            'created_at': head.get('created_at'),
            'matches': matches,
        }
    }), 200


@similarity_bp.get('/motifs')
@require_auth
def list_motifs():
    q = request.args.get('q', '').strip().lower()
    category = request.args.get('category', '').strip()

    query = (
        get_supabase()
        .table('dataset_batik')
        .select('id, name, origin, category, description, image_url, created_at')
        .order('name')
    )
    if category and category.lower() not in {'semua', 'semua kategori', 'all'}:
        query = query.eq('category', category)

    rows = query.execute().data or []
    if q:
        rows = [
            r for r in rows
            if q in (r.get('name') or '').lower()
            or q in (r.get('origin') or '').lower()
            or q in (r.get('description') or '').lower()
        ]

    # Satu perwakilan unik per jenis motif untuk tampilan katalog
    unique_motifs = []
    seen_names: set[str] = set()
    for row in rows:
        key = (row.get('name') or '').strip().lower()
        if key not in seen_names:
            seen_names.add(key)
            unique_motifs.append(row)

    return jsonify({'data': unique_motifs, 'total': len(unique_motifs)}), 200


@similarity_bp.get('/motifs/<motif_id>')
@require_auth
def get_motif_detail(motif_id: str):
    if not is_valid_uuid(motif_id):
        return jsonify({'error': 'motif_id tidak valid.'}), 400

    res = (
        get_supabase()
        .table('dataset_batik')
        .select('id, name, origin, category, description, image_url, created_at')
        .eq('id', motif_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({'error': 'Motif tidak ditemukan.'}), 404
    return jsonify({'data': res.data[0]}), 200