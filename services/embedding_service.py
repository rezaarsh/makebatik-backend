import io
import threading
from pathlib import Path
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.datastructures import FileStorage
from config import Config

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

_ort_session: ort.InferenceSession | None = None
_session_lock = threading.Lock()


class ImageValidationError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def onnx_model_exists() -> bool:
    return Config.RESNET_ONNX_PATH.is_file()


def get_onnx_session() -> ort.InferenceSession:
    global _ort_session
    if _ort_session is not None:
        return _ort_session

    with _session_lock:
        if _ort_session is not None:
            return _ort_session
        if not onnx_model_exists():
            raise FileNotFoundError(
                f'Model ONNX tidak ditemukan di {Config.RESNET_ONNX_PATH}. '
                'Salin resnet50_embedder.onnx ke backend/models/.'
            )
        _ort_session = ort.InferenceSession(
            str(Config.RESNET_ONNX_PATH),
            providers=['CPUExecutionProvider'],
        )
    return _ort_session


def load_image_from_bytes(raw_bytes: bytes, filename: str = 'image.jpg') -> Image.Image:
    if not raw_bytes:
        raise ImageValidationError('File gambar kosong.')

    if len(raw_bytes) > Config.MAX_UPLOAD_BYTES:
        raise ImageValidationError(
            f'Ukuran file melebihi batas maks. {Config.MAX_UPLOAD_MB} MB.',
            status_code=413,
        )

    head = raw_bytes[:512].lstrip().lower()
    if head.startswith(b'<svg') or (head.startswith(b'<?xml') and b'<svg' in head):
        raise ImageValidationError(
            'Format SVG tidak didukung. Gunakan PNG, JPG, atau WEBP.'
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as raw:
            if (raw.format or '').upper() not in Config.ALLOWED_PIL_FORMATS:
                raise ImageValidationError(
                    'Format gambar tidak didukung. Gunakan PNG, JPG, atau WEBP.'
                )
            img = ImageOps.exif_transpose(raw)
            img.load()
            if img.mode in ('RGBA', 'LA') or (
                img.mode == 'P' and 'transparency' in img.info
            ):
                rgba = img.convert('RGBA')
                bg = Image.new('RGB', rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                return bg
            return img.convert('RGB')
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageValidationError(
            f'File "{filename}" tidak dapat dibaca sebagai gambar valid.'
        ) from exc


def validate_and_load_upload(file_storage: FileStorage | None) -> tuple[Image.Image, str]:
    if file_storage is None or not file_storage.filename:
        raise ImageValidationError('File gambar wajib diunggah.')

    safe_name = Path(file_storage.filename).name
    ext = Path(safe_name).suffix.lower()
    mime = (file_storage.mimetype or '').lower()

    if ext == '.svg' or 'svg' in mime:
        raise ImageValidationError(
            'Format SVG tidak didukung. Gunakan PNG, JPG, atau WEBP.'
        )
    if ext not in Config.ALLOWED_EXTENSIONS:
        raise ImageValidationError(
            'Ekstensi file tidak didukung. Gunakan PNG, JPG, atau WEBP.'
        )

    raw_bytes = file_storage.read()
    img = load_image_from_bytes(raw_bytes, filename=safe_name)
    return img, safe_name


def image_to_jpeg_bytes(
    img: Image.Image,
    max_side: int = 768,
    quality: int = 85,
) -> bytes:
    copy_img = img.copy()
    copy_img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copy_img.save(buf, format='JPEG', quality=quality, optimize=True)
    return buf.getvalue()


def extract_embedding(img: Image.Image) -> np.ndarray:
    session = get_onnx_session()
    resized = img.resize((224, 224), Image.Resampling.BILINEAR)
    arr = np.asarray(resized, dtype=np.float32) / 255.0
    arr = (arr - IMAGENET_MEAN) / IMAGENET_STD
    arr = np.transpose(arr, (2, 0, 1))[np.newaxis, ...]
    vec = session.run(['embedding'], {'input': arr})[0][0]
    norm = np.linalg.norm(vec)
    return (vec / (norm + 1e-12)).astype(np.float32)


def to_pgvector_str(vec: np.ndarray) -> str:
    return '[' + ','.join(f'{x:.6f}' for x in vec) + ']'