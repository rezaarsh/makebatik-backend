# Make Batik — Backend API Contract (Fase 1)

Dokumen resmi integrasi Frontend (React + Vite) ↔ Backend (Flask).

## Konfigurasi Dasar
- **Base URL Production (Railway):** `https://makebatik-backend-production.up.railway.app/api`
- **Base URL Lokal:** `http://127.0.0.1:5000/api`
- **CORS Default:** `http://localhost:5173, http://127.0.0.1:5173` (diatur lewat `CORS_ORIGINS` di `backend/.env`)
- **Env Frontend (`.env` di root repo):** `VITE_API_BASE_URL=http://127.0.0.1:5000`
  - **Wajib gunakan URL penuh** (`${import.meta.env.VITE_API_BASE_URL}/api/...`). Jangan pakai path relatif `/api/...` karena `vercel.json` mengarahkan seluruh rute ke `index.html`.
- **Format Error Seragam:**
  ```json
  { "error": "Pesan error singkat untuk pengguna." }
  ```
  *(Khusus error dari provider gambar eksternal kadang menyertakan field opsional `"details"`.)*
- **Kode Status Umum:**
  - `200` OK
  - `201` Created
  - `400` validasi gagal / format `.svg` ditolak / UUID tidak valid
  - `404` data tidak ditemukan
  - `413` ukuran file melebihi 10 MB
  - `429` *rate limit* provider gambar (Cloudflare Workers AI)
  - `500` / `502` / `503` gangguan server, provider eksternal, atau konfigurasi/model belum siap
- **Batasan Upload Gambar (berlaku di semua endpoint file):**
  - Ekstensi diizinkan: **`.png`, `.jpg`, `.jpeg`, `.webp`** (file **`.svg` ditolak**).
  - Ukuran maksimal: **10 MB**.
  - Kirim menggunakan **`multipart/form-data`** dengan objek `File` asli (bukan *base64*).

---

## 1. Health Check

### `GET /api/health`
Mengecek status server Flask, koneksi Supabase, jumlah dataset, dan kesiapan model ONNX.

- **Response `200`:**
  ```json
  {
    "status": "ok",
    "supabase": "connected",
    "dataset_batik_count": 160,
    "onnx_model_ready": true,
    "image_gen_provider": "cloudflare",
    "cloudflare_configured": true,
    "gemini_prompt_configured": true
  }
  ```

---

## 2. Generator Motif

### `POST /api/generate`
Menghasilkan **1 gambar motif batik 2D** per permintaan dan otomatis menyimpannya ke `History` (`is_saved: false`, `is_favorite: false`).

- **Content-Type:** `multipart/form-data` (wajib untuk mode `sketch`; boleh juga `application/json` untuk mode `idea`).
- **Fields:**
  | Field | Tipe | Wajib | Keterangan |
  | :--- | :--- | :--- | :--- |
  | `input_mode` | string | Ya | `"sketch"` atau `"idea"` |
  | `sketch` *(alias: `file`)* | File | Jika `sketch` | File sketsa PNG/JPG/WEBP maks. 10 MB |
  | `prompt` | string | Jika `idea` | 3–500 karakter (opsional pada mode `sketch`, maks. 500) |
  | `style` | string | Opsional | Contoh: `"Tradisional"` |
  | `theme` | string | Opsional | Contoh: `"Flora (Tumbuhan)"` |
  | `complexity` | string | Opsional | `"Sederhana"`, `"Sedang"` (default), `"Detail"` (juga menerima `"Rumit"`) |
  | `color_hex` | string | Opsional | Format `#RRGGBB`, contoh: `"#8B4513"` |

- **Response `201`:**
  ```json
  {
    "data": {
      "id": "uuid",
      "title": "Tradisional - Flora (Tumbuhan)",
      "input_mode": "idea",
      "sketch_url": null,
      "prompt": "motif bunga melati berulang dengan sulur halus",
      "optimized_prompt": "Flat 2D top-down seamless repeating traditional Indonesian batik artwork...",
      "style": "Tradisional",
      "theme": "Flora (Tumbuhan)",
      "complexity": "Sedang",
      "color_hex": "#8B4513",
      "image_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/generated/<id>.jpg",
      "is_saved": false,
      "is_favorite": false,
      "created_at": "2026-12-29T12:28:39.272187+00:00",
      "prompt_source": "gemini",
      "provider": "cloudflare",
      "model_used": "@cf/black-forest-labs/flux-2-klein-4b"
    }
  }
  ```
  *(Catatan: `prompt_source` bernilai `"gemini"` saat optimasi Gemini berhasil, atau `"template"` jika fallback otomatis aktif misalnya saat API Gemini `503` / belum dikonfigurasi.)*

### `GET /api/designs/:id`
Mengambil detail satu desain hasil generasi.

- **Response `200`:** `{ "data": { ...objek desain tanpa prompt_source/provider/model_used } }`

### `PATCH /api/designs/:id/save`
Menyimpan atau melepas desain dari tab **My Designs**.

- **Body (opsional JSON):** `{ "is_saved": true }`. Jika body kosong, backend otomatis *toggle* (`!current`).
- **Response `200`:** `{ "data": { ...objek desain terbaru } }`

### `PATCH /api/designs/:id/favorite`
Menandai atau melepas desain sebagai **Favorit**.

- **Body (opsional JSON):** `{ "is_favorite": true }`. Jika body kosong, backend otomatis *toggle*.
- **Response `200`:** `{ "data": { ...objek desain terbaru } }`

---

## 3. Similarity Search (CBIR) & Katalog Motif

### `POST /api/similarity`
Mencari motif batik paling mirip di `dataset_batik` menggunakan ResNet-50 (ONNX) + `pgvector` cosine similarity. Hasil otomatis dikelompokkan unik per nama motif dan dicatat ke `History`.

- **Content-Type:** `multipart/form-data` (jika kirim file) atau `application/json` (jika hanya kirim `design_id`).
- **Fields:**
  | Field | Tipe | Wajib | Keterangan |
  | :--- | :--- | :--- | :--- |
  | `image` *(alias: `file`)* | File | Salah satu | File gambar PNG/JPG/WEBP maks. 10 MB |
  | `design_id` | UUID string | Salah satu | ID dari `generated_motifs` (tanpa upload ulang) |
  | `check_mode` | string | Opsional | `"whole"` (default) atau `"part"` *(untuk `"part"`, Frontend mengirim gambar hasil crop)* |
  | `top_k` | int | Opsional | `1`–`8`, default `4` |

- **Response `201`:**
  ```json
  {
    "data": {
      "check_id": "uuid",
      "source_type": "upload",
      "source_motif_id": null,
      "query_image_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/queries/<check_id>.jpg",
      "check_mode": "whole",
      "top_score": 63.37,
      "matches": [
        {
          "rank": 1,
          "motif_id": "uuid",
          "name": "Truntum",
          "origin": "Surakarta, Jawa Tengah",
          "category": "Geometris",
          "description": "Motif geometris bernuansa flora-bintang berupa kuncup bunga tanjung atau bintang kecil berulang.",
          "image_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/dataset/truntum/truntum-005.jpg",
          "similarity_percent": 63.37
        }
      ]
    }
  }
  ```
  *(Jika menggunakan `design_id`, `source_type` bernilai `"design"` dan `source_motif_id` terisi UUID desain tersebut.)*

### `GET /api/similarity/:check_id`
Mengambil ulang detail riwayat pemeriksaan kemiripan beserta daftar `matches`.

- **Response `200`:** Format sama dengan `POST /api/similarity`, ditambah field `created_at`.

### `GET /api/motifs`
Daftar motif referensi unik dari dataset (1 perwakilan per jenis motif).

- **Query Params (opsional):**
  - `q`: pencarian pada nama, daerah asal, atau deskripsi
  - `category`: filter *exact* sesuai kategori (`Geometris`, `Awan`, `Tradisional`, `Flora`, `Fauna (Hewan)`, `Parang`); nilai `"Semua"` / `"Semua Kategori"` / `"all"` menampilkan semua
- **Response `200`:**
  ```json
  {
    "data": [
      {
        "id": "uuid",
        "name": "Kawung",
        "origin": "Yogyakarta & Surakarta",
        "category": "Geometris",
        "description": "Motif geometris berupa lingkaran atau oval berulang yang juga dikaitkan dengan bentuk buah aren (kolang-kaling).",
        "image_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/dataset/kawung/kawung-001.jpg",
        "created_at": "2026-12-28T15:38:42.420581+00:00"
      }
    ],
    "total": 8
  }
  ```

### `GET /api/motifs/:motif_id`
Detail satu motif referensi dari dataset.

- **Response `200`:** `{ "data": { "id", "name", "origin", "category", "description", "image_url", "created_at" } }`

---

## 4. Mockup 3D

### `GET /api/mockup/models` *(alias: `GET /api/models-3d`)*
Mengambil daftar file model pakaian 3D (`.glb`) yang aktif dari tabel `mockup_3d_models`.

- **Response `200`:**
  ```json
  {
    "data": [
      {
        "id": "uuid",
        "name": "Kemeja Batik Lengan Panjang",
        "category": "Kemeja",
        "glb_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/models-3d/kemeja.glb",
        "preview_url": null,
        "is_active": true,
        "created_at": "2026-12-29T12:00:00+00:00"
      }
    ]
  }
  ```
  *(Bernilai `[]` selama belum ada aset `.glb` yang diunggah dan didaftarkan.)*

### `POST /api/mockup`
Mencatat sesi visualisasi Mockup 3D dan menyimpan tekstur / *screenshot* hasil render ke Supabase Storage.

- **Content-Type:** `multipart/form-data` atau `application/json`.
- **Fields:**
  - Wajib salah satu sumber tekstur: `motif` (File PNG/JPG/WEBP, alias `file`), `source_motif_id` (UUID dari `generated_motifs`), atau `motif_url` (string URL).
  - Opsional: `model_3d_id` (UUID dari `mockup_3d_models`), `result_image` (File PNG/JPG/WEBP hasil tangkapan *canvas* 3D).
- **Response `201`:**
  ```json
  {
    "data": {
      "id": "uuid",
      "user_id": null,
      "model_3d_id": null,
      "source_motif_id": "uuid",
      "motif_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/...",
      "result_image_url": null,
      "is_saved": false,
      "is_favorite": false,
      "created_at": "2026-12-29T12:50:00+00:00"
    }
  }
  ```

### `PATCH /api/mockup/:session_id/save`
Menyimpan atau melepas sesi mockup dari tab **My Designs**.

- **Body (opsional JSON):** `{ "is_saved": true }`. Jika kosong, otomatis *toggle*.
- **Response `200`:** `{ "data": { ...objek sesi mockup terbaru } }`

### `PATCH /api/mockup/:session_id/favorite`
Menandai atau melepas sesi mockup sebagai **Favorit**.

- **Body (opsional JSON):** `{ "is_favorite": true }`. Jika kosong, otomatis *toggle*.
- **Response `200`:** `{ "data": { ...objek sesi mockup terbaru } }`

---

## 5. My Studio & Dashboard

### `GET /api/studio`
Mengambil daftar item gabungan (`generated`, `mockup`, dan `similarity` khusus tab `history`).

- **Query Params:**
  - `tab`: `"designs"` (default, hanya `is_saved=true`) | `"history"` (semua aktivitas) | `"favorites"` (hanya `is_favorite=true`)
  - `q`: string pencarian judul/prompt/kategori
  - `category`: filter kategori (kosong atau `"Semua"` / `"Semua Kategori"` / `"all"` = semua)
  - `sort`: `"newest"` (default) | `"oldest"`
  - `page`: int (default `1`)
  - `limit`: int (default `8`, maks. `50`)
- **Response `200`:**
  ```json
  {
    "data": [
      {
        "id": "uuid",
        "item_type": "generated",
        "title": "Tradisional - Flora (Tumbuhan)",
        "category": "Flora (Tumbuhan)",
        "image_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/generated/<id>.jpg",
        "is_saved": true,
        "is_favorite": true,
        "created_at": "2026-12-29T12:28:39.272187+00:00"
      }
    ],
    "meta": {
      "tab": "designs",
      "page": 1,
      "limit": 8,
      "total": 1,
      "total_pages": 1
    }
  }
  ```
- **Perbedaan field tambahan per `item_type`:**
  - `"generated"`: menyertakan `input_mode`, `sketch_url`, `prompt`, `optimized_prompt`, `style`, `theme`, `complexity`, `color_hex`.
  - `"mockup"`: menyertakan `motif_url`, `model_3d_id` (`title` default `"Mockup 3D Batik"`, `category` `"Mockup 3D"`).
  - `"similarity"` *(hanya muncul di tab `history`)*: menyertakan `top_score`, `check_mode` (`is_saved` dan `is_favorite` selalu `false`; gunakan `id`-nya untuk membuka detail via `GET /api/similarity/:id`).

### `GET /api/dashboard/recent`
Mengambil riwayat aktivitas terbaru lintas fitur (`generated`, `mockup`, dan `similarity`).

- **Query Params:** `limit` (int `1`–`20`, default `5`).
- **Response `200`:** `{ "data": [ ...item dengan format sama seperti /api/studio ] }`