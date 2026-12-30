import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote
import requests
from config import Config

GITHUB_RELEASE_RE = re.compile(
    r'^https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/(.+)$'
)
MIN_EXPECTED_BYTES = 1_000_000  # cegah file error HTML tersimpan sebagai .onnx


def _resolve_github_private_asset(url: str, token: str) -> str:
    match = GITHUB_RELEASE_RE.match(url)
    if not match:
        return url

    owner, repo, tag, filename = match.groups()
    filename = unquote(filename)
    api_url = f'https://api.github.com/repos/{owner}/{repo}/releases/tags/{tag}'
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    resp = requests.get(api_url, headers=headers, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f'Gagal membaca metadata GitHub Release ({resp.status_code}): '
            f'{resp.text[:300]}'
        )

    for asset in resp.json().get('assets', []):
        if asset.get('name') == filename:
            return asset['url']

    raise RuntimeError(
        f'Asset "{filename}" tidak ditemukan di release tag "{tag}".'
    )


def download_model() -> None:
    target: Path = Config.RESNET_ONNX_PATH
    if target.is_file() and target.stat().st_size >= MIN_EXPECTED_BYTES:
        size_mb = target.stat().st_size / (1024 * 1024)
        print(f'[OK] Model sudah ada di {target} ({size_mb:.2f} MB), lewati unduhan.')
        return

    url = os.getenv('RESNET_ONNX_URL', '').strip()
    if not url:
        raise RuntimeError('RESNET_ONNX_URL belum diatur di environment variables.')

    token = os.getenv('GITHUB_TOKEN', '').strip()
    headers: dict[str, str] = {}
    download_url = url

    if token:
        if GITHUB_RELEASE_RE.match(url):
            print('[INFO] Mengambil URL aset GitHub Release privat via API...')
            download_url = _resolve_github_private_asset(url, token)
        if 'api.github.com' in download_url:
            headers['Authorization'] = f'Bearer {token}'
            headers['Accept'] = 'application/octet-stream'

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + '.tmp')

    print(f'[INFO] Mengunduh model ONNX ke {target} ...')
    try:
        with requests.get(download_url, headers=headers, stream=True, timeout=180) as resp:
            if resp.status_code != 200:
                raise RuntimeError(
                    f'Gagal mengunduh model ({resp.status_code}): {resp.text[:300]}'
                )
            content_type = (resp.headers.get('Content-Type') or '').lower()
            if 'text/html' in content_type:
                raise RuntimeError(
                    'URL mengembalikan halaman HTML, bukan file .onnx. '
                    'Jika repo privat, pastikan GITHUB_TOKEN sudah diisi.'
                )

            downloaded = 0
            with tmp_path.open('wb') as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)

        if downloaded < MIN_EXPECTED_BYTES:
            raise RuntimeError(
                f'Ukuran unduhan terlalu kecil ({downloaded} bytes). '
                'Periksa URL aset atau izin token.'
            )

        tmp_path.replace(target)
        print(f'[OK] Model selesai diunduh: {target} ({downloaded / (1024 * 1024):.2f} MB).')
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    try:
        download_model()
    except Exception as exc:
        print(f'[ERROR] {exc}', file=sys.stderr)
        sys.exit(1)