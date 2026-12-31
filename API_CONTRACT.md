# Make Batik — Backend API Contract (Fase 1 + Auth)

Dokumen resmi integrasi Frontend (React + Vite) ↔ Backend (Flask).

## Konfigurasi Dasar
- **Base URL Production (Railway):** `https://makebatik-backend-production.up.railway.app/api`
- **Base URL Lokal:** `http://127.0.0.1:5000/api`
- **CORS:** diatur lewat env `CORS_ORIGINS` (default lokal `http://localhost:5173, http://127.0.0.1:5173`, produksi mengizinkan `https://makebatikk.vercel.app`) serta menerima header `Authorization`.
- **Env Frontend (`.env` di root repo / Environment Variables Vercel):**
  - Lokal: `VITE_API_BASE_URL=http://127.0.0.1:5000`
  - Produksi: `VITE_API_BASE_URL=https://makebatik-backend-production.up.railway.app`
  - **Wajib gunakan URL penuh** (`${import.meta.env.VITE_API_BASE_URL}/api/...`). Jangan pakai path relatif `/api/...` karena `vercel.json` mengarahkan seluruh rute SPA ke `index.html`.
  - Frontend **tidak perlu** memasang SDK atau key Supabase—seluruh proses autentikasi berjalan lewat backend.
- **Autentikasi & Isolasi Data:**
  - Semua endpoint **selain** `GET /api/health` dan endpoint publik `/api/auth/{register, login, resend-verification, refresh}` **wajib** menyertakan header:
    ```http
    Authorization: Bearer <access_token>
    ```
  - Data pengguna (`generated_motifs`, `mockup_sessions`, `similarity_checks`) diisolasi otomatis berdasarkan `user_id` milik token yang sedang login. Akses ke ID milik user lain atau data lama (`user_id: null`) mengembalikan `404 Not Found`.
  - Katalog referensi (`dataset_batik` dan `mockup_3d_models`) tetap wajib login, tetapi datanya bersifat global (sama untuk semua akun).
- **Format Error Seragam:**
  ```json
  { "error": "Pesan error singkat untuk pengguna." }
  ```
  *(Endpoint autentikasi dan proteksi token turut menyertakan field `"code"` untuk memudahkan penanganan di UI, misalnya `UNAUTHORIZED`, `INVALID_TOKEN`, `EMAIL_NOT_CONFIRMED`, `INVALID_NAME`, `INVALID_REFRESH_TOKEN`, atau `AUTH_CONFIG_MISSING`. Error provider gambar eksternal kadang menyertakan field opsional `"details"`.)*
- **Kode Status Umum:**
  - `200` OK
  - `201` Created
  - `400` validasi gagal / format `.svg` ditolak / UUID tidak valid
  - `401` token tidak ada, tidak valid, atau kedaluwarsa (`UNAUTHORIZED` / `INVALID_TOKEN` / `INVALID_REFRESH_TOKEN`)
  - `403` akses ditolak / email belum dikonfirmasi (`EMAIL_NOT_CONFIRMED`)
  - `404` data tidak ditemukan atau bukan milik akun yang sedang login
  - `409` konflik data (contoh: email sudah terdaftar / `EMAIL_EXISTS`)
  - `413` ukuran file melebihi 10 MB
  - `429` *rate limit* provider gambar (Cloudflare Workers AI) atau SMTP email Supabase
  - `500` / `502` / `503` gangguan server, provider eksternal, database, atau konfigurasi/model belum siap
- **Batasan Upload Gambar (berlaku di semua endpoint file):**
  - Ekstensi diizinkan: **`.png`, `.jpg`, `.jpeg`, `.webp`** (file **`.svg` ditolak**).
  - Ukuran maksimal: **10 MB**.
  - Kirim menggunakan **`multipart/form-data`** dengan objek `File` asli (bukan *base64*).

---

## 1. Health Check

### `GET /api/health`
**Akses:** Publik (tanpa token).  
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

## 2. Autentikasi

Seluruh endpoint autentikasi berjalan melalui Supabase Auth REST API di backend. Pendaftaran akun baru **wajib konfirmasi email** sebelum bisa login.

### `POST /api/auth/register`
**Akses:** Publik.  
Mendaftarkan akun baru dan memicu pengiriman email konfirmasi menuju `redirect_to` (jika valid) atau default `${FRONTEND_URL}/auth/callback` (`https://makebatikk.vercel.app/auth/callback`).

- **Content-Type:** `application/json`
- **Body:**
  | Field | Tipe | Wajib | Keterangan |
  | :--- | :--- | :--- | :--- |
  | `full_name` | string | Ya | Minimal 2 karakter |
  | `email` | string | Ya | Alamat email valid (otomatis di-*trim* dan diubah ke huruf kecil) |
  | `password` | string | Ya | Minimal 8 karakter |
  | `redirect_to` | string | Opsional | URL callback tujuan setelah klik email; hanya diterima jika diawali salah satu origin di `CORS_ORIGINS` atau `FRONTEND_URL` (selain itu fallback ke `${FRONTEND_URL}/auth/callback`) |

- **Response `201`:**
  ```json
  {
    "data": {
      "user": {
        "id": "uuid",
        "email": "user@example.com",
        "full_name": "Nama Lengkap",
        "role": "user"
      },
      "email_confirmation_required": true,
      "message": "Pendaftaran berhasil. Silakan klik link konfirmasi di email Anda sebelum login."
    }
  }
  ```
  *(Belum mengembalikan `access_token` sampai user mengklik tautan konfirmasi di email.)*

- **Error:**
  - `400` `INVALID_NAME`: `"Nama lengkap minimal 2 karakter."`
  - `400` `INVALID_EMAIL`: `"Format email tidak valid."`
  - `400` `WEAK_PASSWORD`: `"Password minimal 8 karakter."`
  - `409` `EMAIL_EXISTS`: `"Email sudah terdaftar. Silakan login."` atau `"Email sudah terdaftar. Silakan login atau cek email konfirmasi Anda."` *(saat Confirm Email aktif dan Supabase mengembalikan `identities: []`)*
  - `400` / `502` `REGISTER_FAILED` *(atau kode error huruf besar dari Supabase)*
  - `500` `AUTH_CONFIG_MISSING`: `"SUPABASE_ANON_KEY belum diatur di server."`

### `POST /api/auth/login`
**Akses:** Publik.  
Menukar email & password menjadi sesi token.

- **Content-Type:** `application/json`
- **Body:**
  ```json
  {
    "email": "user@example.com",
    "password": "Password123"
  }
  ```
- **Response `200`:**
  ```json
  {
    "data": {
      "access_token": "<jwt_access_token>",
      "refresh_token": "<refresh_token>",
      "token_type": "bearer",
      "expires_in": 3600,
      "expires_at": 1767178000,
      "user": {
        "id": "uuid",
        "email": "user@example.com",
        "full_name": "Nama Lengkap",
        "role": "user",
        "email_confirmed_at": "2026-12-31T09:07:47.811774Z",
        "created_at": "2026-12-31T09:07:14.872544+00:00"
      }
    }
  }
  ```
- **Error:**
  - `400` `INVALID_CREDENTIALS`: `"Email dan password wajib diisi."` *(termasuk jika format email tidak valid)*
  - `401` `INVALID_CREDENTIALS`: `"Email atau password salah."`
  - `403` `EMAIL_NOT_CONFIRMED`: `"Email belum dikonfirmasi. Silakan klik link verifikasi di email Anda."` *(tampilkan tombol kirim ulang yang memanggil `POST /api/auth/resend-verification`)*
  - `401` / `502` `LOGIN_FAILED` *(atau kode error huruf besar dari Supabase)*
  - `500` `AUTH_CONFIG_MISSING`: `"SUPABASE_ANON_KEY belum diatur di server."`

### `POST /api/auth/resend-verification`
**Akses:** Publik.  
Mengirim ulang email tautan konfirmasi untuk akun yang belum terverifikasi.

- **Content-Type:** `application/json`
- **Body:**
  | Field | Tipe | Wajib | Keterangan |
  | :--- | :--- | :--- | :--- |
  | `email` | string | Ya | Alamat email valid |
  | `redirect_to` | string | Opsional | Aturan validasi sama seperti `POST /api/auth/register` |

- **Response `200`:**
  ```json
  {
    "data": {
      "message": "Jika email terdaftar dan belum dikonfirmasi, link verifikasi baru telah dikirim."
    }
  }
  ```
  *(Gunakan *cooldown* pada tombol kirim ulang di frontend untuk menghindari `429` dari batas kirim SMTP Supabase.)*

- **Error:**
  - `400` `INVALID_EMAIL`: `"Format email tidak valid."`
  - `429` atau `400` `RESEND_FAILED` *(atau kode error huruf besar dari Supabase)*
  - `500` `AUTH_CONFIG_MISSING`: `"SUPABASE_ANON_KEY belum diatur di server."`

### `POST /api/auth/refresh`
**Akses:** Publik.  
Memperbarui `access_token` yang sudah kedaluwarsa menggunakan `refresh_token`.

- **Content-Type:** `application/json`
- **Body:**
  ```json
  { "refresh_token": "<refresh_token>" }
  ```
- **Response `200`:** format sama seperti `POST /api/auth/login` (mengembalikan `access_token` baru, `refresh_token` baru, dan data `user`).
- **Error:**
  - `400` `MISSING_REFRESH_TOKEN`: `"Refresh token wajib diisi."`
  - `401` `INVALID_REFRESH_TOKEN`: `"Sesi telah berakhir. Silakan login kembali."` *(hapus sesi dan arahkan user ke `/login`)*
  - `500` `AUTH_CONFIG_MISSING`: `"SUPABASE_ANON_KEY belum diatur di server."`

### `GET /api/auth/me`
**Akses:** Wajib Bearer Token.  
Mengambil profil user yang sedang aktif berdasarkan `access_token`.

- **Response `200`:**
  ```json
  {
    "data": {
      "user": {
        "id": "uuid",
        "email": "user@example.com",
        "full_name": "Nama Lengkap",
        "role": "user",
        "email_confirmed_at": "2026-12-31T09:07:47.811774Z",
        "created_at": "2026-12-31T09:07:14.872544+00:00"
      }
    }
  }
  ```
- **Error:** `401` `UNAUTHORIZED` (header tidak dikirim/salah format) atau `401` `INVALID_TOKEN` (`"Token tidak valid atau sudah kedaluwarsa."` / `"Token tidak valid."`).

### `POST /api/auth/logout`
**Akses:** Wajib Bearer Token.  
Mengakhiri sesi aktif di Supabase. Setelah dipanggil, `access_token` (`401 INVALID_TOKEN`) dan `refresh_token` (`401 INVALID_REFRESH_TOKEN`) sesi tersebut tidak lagi berlaku.

- **Response `200`:**
  ```json
  { "data": { "message": "Berhasil logout." } }
  ```
- **Error:** `400` `LOGOUT_FAILED`: `"Gagal keluar dari sesi."` (atau `401` `UNAUTHORIZED` / `INVALID_TOKEN` dari `@require_auth`).

### Catatan Alur Auth di Frontend
1. Siapkan rute `/login`, `/register`, dan `/auth/callback`.
2. Pastikan `vercel.json` memiliki *rewrite* SPA ke `/index.html` agar URL konfirmasi email `/auth/callback` tidak mengembalikan `404`.
3. Di `/auth/callback`, baca `window.location.hash`:
   - Jika terdapat `access_token` & `refresh_token` → simpan ke *storage*, panggil `GET /api/auth/me`, lalu arahkan ke dashboard.
   - Jika terdapat `error` / `error_description` (mis. tautan kedaluwarsa) → tampilkan pesan beserta form `resend-verification`.
4. Buat helper `fetch` yang otomatis menyisipkan `Authorization: Bearer <access_token>` ke semua endpoint selain `/api/health` dan `/api/auth/{register,login,resend-verification,refresh}`. Jika respons mengembalikan `401`, coba `POST /api/auth/refresh` **satu kali** lalu ulangi permintaan; jika gagal juga, hapus sesi dan arahkan ke `/login`.
5. Proteksi semua halaman fitur (Dashboard, Generate, Similarity, Mockup 3D, Studio) agar mengarahkan ke `/login` saat belum ada sesi, serta tampilkan `user.full_name` dan tombol Logout.

## 3. Generator Motif

### `POST /api/generate`
**Akses:** Wajib Bearer Token (`user_id` diisi otomatis dari token).  
Menghasilkan **1 gambar motif batik 2D** per permintaan dan otomatis menyimpannya ke `History` milik user (`is_saved: false`, `is_favorite: false`).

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
**Akses:** Wajib Bearer Token (terisolasi per `user_id`; `404` jika milik user lain).  
Mengambil detail satu desain hasil generasi milik user yang sedang login.

- **Response `200`:** `{ "data": { ...objek desain tanpa prompt_source/provider/model_used } }`

### `PATCH /api/designs/:id/save`
**Akses:** Wajib Bearer Token (terisolasi per `user_id`; `404` jika milik user lain).  
Menyimpan atau melepas desain dari tab **My Designs**.

- **Body (opsional JSON):** `{ "is_saved": true }`. Jika body kosong, backend otomatis *toggle* (`!current`).
- **Response `200`:** `{ "data": { ...objek desain terbaru } }`

### `PATCH /api/designs/:id/favorite`
**Akses:** Wajib Bearer Token (terisolasi per `user_id`; `404` jika milik user lain).  
Menandai atau melepas desain sebagai **Favorit**.

- **Body (opsional JSON):** `{ "is_favorite": true }`. Jika body kosong, backend otomatis *toggle*.
- **Response `200`:** `{ "data": { ...objek desain terbaru } }`

---

## 4. Similarity Search (CBIR) & Katalog Motif

### `POST /api/similarity`
**Akses:** Wajib Bearer Token (`user_id` diisi otomatis dari token).  
Mencari motif batik paling mirip di `dataset_batik` menggunakan ResNet-50 (ONNX) + `pgvector` cosine similarity. Hasil otomatis dikelompokkan unik per nama motif dan dicatat ke `History` milik user.

- **Content-Type:** `multipart/form-data` (jika kirim file) atau `application/json` (jika hanya kirim `design_id`).
- **Fields:**
  | Field | Tipe | Wajib | Keterangan |
  | :--- | :--- | :--- | :--- |
  | `image` *(alias: `file`)* | File | Salah satu | File gambar PNG/JPG/WEBP maks. 10 MB |
  | `design_id` | UUID string | Salah satu | ID dari `generated_motifs` **milik user sendiri** (`404` jika milik user lain) |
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
      "top_score": 100.0,
      "matches": [
        {
          "rank": 1,
          "motif_id": "uuid",
          "name": "Kawung",
          "origin": "Yogyakarta & Surakarta",
          "category": "Geometris",
          "description": "Motif geometris berupa lingkaran atau oval berulang yang juga dikaitkan dengan bentuk buah aren (kolang-kaling).",
          "image_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/dataset/kawung/kawung-001.jpg",
          "similarity_percent": 100.0
        }
      ]
    }
  }
  ```
  *(Jika menggunakan `design_id`, `source_type` bernilai `"design"` dan `source_motif_id` terisi UUID desain tersebut.)*

### `GET /api/similarity/:check_id`
**Akses:** Wajib Bearer Token (terisolasi per `user_id`; `404` jika milik user lain).  
Mengambil ulang detail riwayat pemeriksaan kemiripan beserta daftar `matches`.

- **Response `200`:** Format sama dengan `POST /api/similarity`, ditambah field `created_at`.

### `GET /api/motifs`
**Akses:** Wajib Bearer Token (katalog global).  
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
**Akses:** Wajib Bearer Token (katalog global).  
Detail satu motif referensi dari dataset.

- **Response `200`:** `{ "data": { "id", "name", "origin", "category", "description", "image_url", "created_at" } }`

---

## 5. Mockup 3D

### `GET /api/mockup/models` *(alias: `GET /api/models-3d`)*
**Akses:** Wajib Bearer Token (katalog global).  
Mengambil daftar file model pakaian 3D (`.glb`) yang aktif dari tabel `mockup_3d_models`.

- **Response `200`:**
  ```json
  {
    "data": [
      {
        "id": "3e2a9bc8-ed88-4667-a781-1254ec4ec0af",
        "name": "Kemeja Batik",
        "category": "Kemeja",
        "glb_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/models-3d/white-dress-shirt.glb",
        "preview_url": null,
        "is_active": true,
        "created_at": "2026-12-29T13:35:34.867302+00:00"
      }
    ]
  }
  ```

### `POST /api/mockup`
**Akses:** Wajib Bearer Token (`user_id` diisi otomatis dari token).  
Mencatat sesi visualisasi Mockup 3D dan menyimpan tekstur / *screenshot* hasil render ke Supabase Storage.

- **Content-Type:** `multipart/form-data` atau `application/json`.
- **Fields:**
  - Wajib salah satu sumber tekstur: `motif` (File PNG/JPG/WEBP, alias `file`), `source_motif_id` (UUID dari `generated_motifs` **milik user sendiri**; `404` jika milik user lain), atau `motif_url` (string URL).
  - Opsional: `model_3d_id` (UUID dari `mockup_3d_models`), `result_image` (File PNG/JPG/WEBP hasil tangkapan *canvas* 3D).
- **Response `201`:**
  ```json
  {
    "data": {
      "id": "uuid",
      "user_id": "uuid",
      "model_3d_id": "3e2a9bc8-ed88-4667-a781-1254ec4ec0af",
      "source_motif_id": "uuid",
      "motif_url": "https://<project-ref>.supabase.co/storage/v1/object/public/make-batik-assets/...",
      "result_image_url": null,
      "is_saved": false,
      "is_favorite": false,
      "created_at": "2026-12-31T09:50:00+00:00"
    }
  }
  ```

### `PATCH /api/mockup/:session_id/save`
**Akses:** Wajib Bearer Token (terisolasi per `user_id`; `404` jika milik user lain).  
Menyimpan atau melepas sesi mockup dari tab **My Designs**.

- **Body (opsional JSON):** `{ "is_saved": true }`. Jika kosong, otomatis *toggle*.
- **Response `200`:** `{ "data": { ...objek sesi mockup terbaru } }`

### `PATCH /api/mockup/:session_id/favorite`
**Akses:** Wajib Bearer Token (terisolasi per `user_id`; `404` jika milik user lain).  
Menandai atau melepas sesi mockup sebagai **Favorit**.

- **Body (opsional JSON):** `{ "is_favorite": true }`. Jika kosong, otomatis *toggle*.
- **Response `200`:** `{ "data": { ...objek sesi mockup terbaru } }`

---

## 6. My Studio & Dashboard

### `GET /api/studio`
**Akses:** Wajib Bearer Token (terisolasi per `user_id`).  
Mengambil daftar item gabungan milik user yang sedang login (`generated`, `mockup`, dan `similarity` khusus tab `history`).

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
        "created_at": "2026-12-31T09:46:19.093911+00:00"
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
**Akses:** Wajib Bearer Token (terisolasi per `user_id`).  
Mengambil riwayat aktivitas terbaru milik user yang sedang login lintas fitur (`generated`, `mockup`, dan `similarity`).

- **Query Params:** `limit` (int `1`–`20`, default `5`).
- **Response `200`:** `{ "data": [ ...item dengan format sama seperti /api/studio ] }`

---

## Ringkasan Akses Endpoint

| Method & Path | Auth | Cakupan Data |
| :--- | :--- | :--- |
| `GET /api/health` | Publik | Status server |
| `POST /api/auth/register` | Publik | Akun baru (wajib verifikasi email) |
| `POST /api/auth/login` | Publik | Sesi token |
| `POST /api/auth/resend-verification` | Publik | Email verifikasi ulang |
| `POST /api/auth/refresh` | Publik | Perbarui sesi token |
| `GET /api/auth/me` | Bearer | Profil akun aktif |
| `POST /api/auth/logout` | Bearer | Putus sesi aktif |
| `GET /api/motifs`, `GET /api/motifs/:motif_id` | Bearer | Global |
| `GET /api/mockup/models` (`GET /api/models-3d`) | Bearer | Global |
| `POST /api/generate`, `GET /api/designs/:id`, `PATCH /api/designs/:id/{save,favorite}` | Bearer | Per user (`user_id`) |
| `POST /api/similarity`, `GET /api/similarity/:check_id` | Bearer | Per user (`user_id`) |
| `POST /api/mockup`, `PATCH /api/mockup/:session_id/{save,favorite}` | Bearer | Per user (`user_id`) |
| `GET /api/studio`, `GET /api/dashboard/recent` | Bearer | Per user (`user_id`) |