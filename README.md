# Face Recognition HRD

Microservice pengenalan wajah untuk **Laravel HRD** (stancl/tenancy).  
Stack: **FastAPI** + **InsightFace** + **MySQL** + **Redis**.

Diadaptasi dari `face-recognition` (sekolah_gateway) agar selaras dengan HRD:

| Aspek | Nilai HRD |
|---|---|
| Central DB | `hrd_central` |
| Tenant ID | string (`demo`, …) |
| Tenant DB | `hrd_tenant_{id}` |
| Subjek wajah | `employees.id` |
| Tabel | `face_enrollments` (satu tabel per DB tenant) |

## Fitur

- Enroll / verify / identify wajah per tenant
- Verify 1:1 untuk absensi (cocok dipanggil dari Laravel setelah GPS)
- Liveness ringan (ukuran wajah + deteksi score)
- Redis cache untuk encoding
- Opsional `X-API-Key`
- Auto-create tabel `face_enrollments` jika belum ada

## Prasyarat

- Python 3.10+
- MySQL (HRD sudah jalan)
- Redis
- C++ Build Tools (Windows, untuk insightface)

## Instalasi

```bash
cd C:\laragon\www\face-recognition-hrd
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Sesuaikan `.env` agar sama dengan HRD (`DB_*`, `TENANCY_DATABASE_PREFIX`).

## Menjalankan

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8001
```

- Swagger: http://localhost:8001/docs  
- Health: http://localhost:8001/health  

Port default **8001** agar tidak bentrok dengan service face-recognition lama (8000).

## Endpoint utama (untuk Laravel)

### Enroll wajah karyawan
`POST /enroll` multipart:
- `tenant_id` (string)
- `employee_id` (int)
- `name` (opsional)
- `file` (gambar)

### Verify absensi
`POST /verify` multipart:
- `tenant_id`
- `employee_id`
- `file`
- `threshold` (opsional, default 0.35)

Response sukses cocok:
```json
{
  "success": true,
  "verified": true,
  "message": "Verifikasi berhasil, wajah cocok",
  "employee_id": 1,
  "distance": 0.21,
  "liveness": { "liveness_passed": true }
}
```

### Lainnya
- `POST /identify` — 1:N dalam tenant
- `POST /encode` / `/compare` / `/detect` — utilitas tanpa DB
- `GET /enrollments/{tenant_id}`
- `DELETE /enrollments/{tenant_id}/employee/{employee_id}`

Jika `API_KEY` di `.env` terisi, kirim header `X-API-Key`.

## Integrasi Laravel (ringkas)

```
AttendanceCheckInController
  → GPS + geofence (sudah ada)
  → Http::attach('file', ...)->post(FACE_SERVICE_URL.'/verify', [
        'tenant_id' => tenant('id'),
        'employee_id' => $employee->id,
     ])
  → jika verified → checkInGps / checkOutGps
```

Env HRD (nanti):
```
FACE_SERVICE_URL=http://127.0.0.1:8001
FACE_SERVICE_API_KEY=
```

## Tabel face_enrollments

SQL manual: `database/migrations/create_face_enrollments.sql`  
Atau biarkan service membuat otomatis saat operasi pertama.
