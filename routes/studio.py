import math
from flask import Blueprint, g, jsonify, request
from routes.generator import serialize_design
from services.supabase_client import get_supabase
from utils.auth import require_auth

studio_bp = Blueprint('studio', __name__)


def _serialize_mockup_item(row: dict) -> dict:
    return {
        'id': row['id'],
        'item_type': 'mockup',
        'title': 'Mockup 3D Batik',
        'category': 'Mockup 3D',
        'image_url': row.get('result_image_url') or row.get('motif_url'),
        'motif_url': row.get('motif_url'),
        'model_3d_id': row.get('model_3d_id'),
        'is_saved': bool(row.get('is_saved', False)),
        'is_favorite': bool(row.get('is_favorite', False)),
        'created_at': row.get('created_at'),
    }


def _serialize_similarity_item(row: dict) -> dict:
    top_score = float(row['top_score']) if row.get('top_score') is not None else 0.0
    return {
        'id': row['id'],
        'item_type': 'similarity',
        'title': f'Cek Kemiripan ({top_score:.0f}%)',
        'category': 'Similarity',
        'image_url': row.get('query_image_url'),
        'top_score': top_score,
        'check_mode': row.get('check_mode'),
        'is_saved': False,
        'is_favorite': False,
        'created_at': row.get('created_at'),
    }


def _collect_items(tab: str, user_id: str) -> list[dict]:
    sb = get_supabase()
    items: list[dict] = []

    gen_query = sb.table('generated_motifs').select('*').eq('user_id', user_id)
    if tab == 'designs':
        gen_query = gen_query.eq('is_saved', True)
    elif tab == 'favorites':
        gen_query = gen_query.eq('is_favorite', True)
    for row in gen_query.execute().data or []:
        serialized = serialize_design(row)
        serialized['item_type'] = 'generated'
        serialized['category'] = row.get('theme') or row.get('style') or 'Generasi AI'
        items.append(serialized)

    mockup_query = sb.table('mockup_sessions').select('*').eq('user_id', user_id)
    if tab == 'designs':
        mockup_query = mockup_query.eq('is_saved', True)
    elif tab == 'favorites':
        mockup_query = mockup_query.eq('is_favorite', True)
    for row in mockup_query.execute().data or []:
        items.append(_serialize_mockup_item(row))

    if tab == 'history':
        sim_rows = (
            sb.table('similarity_checks')
            .select('*')
            .eq('user_id', user_id)
            .execute()
            .data
            or []
        )
        for row in sim_rows:
            items.append(_serialize_similarity_item(row))

    return items


@studio_bp.get('/studio')
@require_auth
def get_studio_items():
    tab = request.args.get('tab', 'designs').strip().lower()
    if tab not in {'designs', 'history', 'favorites'}:
        return jsonify({'error': 'tab harus "designs", "history", atau "favorites".'}), 400

    q = request.args.get('q', '').strip().lower()
    category = request.args.get('category', '').strip().lower()
    sort_order = request.args.get('sort', 'newest').strip().lower()
    try:
        page = max(1, int(request.args.get('page', 1)))
        limit = max(1, min(50, int(request.args.get('limit', 8))))
    except (ValueError, TypeError):
        return jsonify({'error': 'page dan limit harus berupa angka.'}), 400

    items = _collect_items(tab, g.user['id'])

    if q:
        items = [
            item for item in items
            if q in (item.get('title') or '').lower()
            or q in (item.get('prompt') or '').lower()
            or q in (item.get('category') or '').lower()
        ]
    if category and category not in {'semua', 'semua kategori', 'semua katagori', 'all'}:
        items = [
            item for item in items
            if category in (item.get('category') or '').lower()
            or category in (item.get('style') or '').lower()
            or category in (item.get('theme') or '').lower()
        ]

    items.sort(
        key=lambda x: x.get('created_at') or '',
        reverse=(sort_order != 'oldest'),
    )

    total = len(items)
    total_pages = max(1, math.ceil(total / limit))
    start = (page - 1) * limit
    paged = items[start : start + limit]

    return jsonify({
        'data': paged,
        'meta': {
            'tab': tab,
            'page': page,
            'limit': limit,
            'total': total,
            'total_pages': total_pages,
        },
    }), 200


@studio_bp.get('/dashboard/recent')
@require_auth
def get_recent_activity():
    try:
        limit = max(1, min(20, int(request.args.get('limit', 5))))
    except (ValueError, TypeError):
        return jsonify({'error': 'limit harus berupa angka.'}), 400

    items = _collect_items('history', g.user['id'])
    items.sort(key=lambda x: x.get('created_at') or '', reverse=True)
    return jsonify({'data': items[:limit]}), 200