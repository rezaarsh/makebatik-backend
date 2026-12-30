import logging
from google import genai
from google.genai import types
from config import Config
from services.supabase_client import is_placeholder

logger = logging.getLogger(__name__)

COMPLEXITY_MAP = {
    'sederhana': 'minimalist, clean open spacing, bold simple repeating shapes',
    'sedang': 'balanced medium density, harmonious decorative details',
    'detail': 'intricate high-detail ornamentation, fine dotwork (isen-isen), dense motifs',
    'rumit': 'intricate high-detail ornamentation, fine dotwork (isen-isen), dense motifs',
}


def _build_template_prompt(
    input_mode: str,
    user_prompt: str,
    style: str,
    theme: str,
    complexity: str,
    color_hex: str,
) -> str:
    comp_desc = COMPLEXITY_MAP.get(
        complexity.strip().lower(), COMPLEXITY_MAP['sedang']
    )
    parts = [
        'Flat 2D orthographic top-down seamless repeating Indonesian batik surface pattern artwork',
    ]
    if style:
        parts.append(f'{style} batik style')
    if theme:
        parts.append(f'inspired by {theme} motifs')
    if user_prompt:
        parts.append(f'featuring elements of: {user_prompt}')
    elif input_mode == 'sketch':
        parts.append('strictly following the composition, contours, and layout of the reference line sketch')

    parts.append(comp_desc)
    if color_hex:
        parts.append(f'dominant primary color palette centered on {color_hex} with harmonious warm batik tones')
    parts.append(
        'full-bleed edge-to-edge textile design, crisp vector-like hand-drawn wax-resist lines, '
        'even flat lighting, no 3D folds, no shadows, no frame, no border, no text, no watermark'
    )
    return ', '.join(parts)


def build_optimized_prompt(
    input_mode: str,
    user_prompt: str = '',
    style: str = '',
    theme: str = '',
    complexity: str = 'Sedang',
    color_hex: str = '',
    sketch_bytes: bytes | None = None,
) -> dict[str, str]:
    fallback = _build_template_prompt(
        input_mode=input_mode,
        user_prompt=user_prompt,
        style=style,
        theme=theme,
        complexity=complexity,
        color_hex=color_hex,
    )

    if is_placeholder(Config.GEMINI_API_KEY) or is_placeholder(Config.GEMINI_TEXT_MODEL):
        return {'optimized_prompt': fallback, 'prompt_source': 'template'}

    try:
        client = genai.Client(api_key=Config.GEMINI_API_KEY)
        instruction = (
            'You are an expert prompt engineer for flat 2D Indonesian batik pattern generation.\n'
            'Write ONE concise English prompt (max 90 words) describing a flat 2D top-down seamless '
            'repeating batik artwork. Do NOT include markdown, quotes, bullet points, or preamble.\n'
            'STRICT RULES: Avoid words like apparel, fashion, shirt, garment, wear, or person. '
            'Require full-bleed flat lighting, crisp hand-drawn wax-resist linework, no borders, no text, no watermark.\n'
            f'Mode: {input_mode}\n'
            f'Style: {style or "Tradisional"}\n'
            f'Theme: {theme or "Flora"}\n'
            f'Complexity: {complexity or "Sedang"}\n'
            f'Primary color hex: {color_hex or "none specified"}\n'
            f'User note: {user_prompt or "none"}'
        )

        contents: list = [instruction]
        if input_mode == 'sketch' and sketch_bytes:
            contents.append(
                'Describe the key motif shapes and spatial arrangement from this sketch '
                'so the generated batik pattern preserves its structure.'
            )
            contents.append(
                types.Part.from_bytes(data=sketch_bytes, mime_type='image/jpeg')
            )

        response = client.models.generate_content(
            model=Config.GEMINI_TEXT_MODEL,
            contents=contents,
        )
        refined = (response.text or '').strip().strip('"').replace('\n', ' ')
        if len(refined) >= 20:
            return {'optimized_prompt': refined, 'prompt_source': 'gemini'}
    except Exception as exc:
        logger.warning('Gemini prompt optimization fallback ke template: %s', exc)

    return {'optimized_prompt': fallback, 'prompt_source': 'template'}