# Face Recognition HRD — API Docs

Base URL (local): `http://localhost:8001`  
Auth: header `X-API-Key` jika `API_KEY` di `.env` terisi.  
Content-Type upload: `multipart/form-data`

---

## Health
`GET /health`

```json
{ "status": "ok", "version": "1.0.0", "service": "face-recognition-hrd", "tenancy_prefix": "hrd_tenant_" }
```

---

## Encode
`POST /encode` — `file`

```json
{ "encoding": [0.012, -0.045, "...512 floats"] }
```

## Compare
`POST /compare` — `file`, `encoding` (JSON string), `threshold?`

```json
{ "match": true, "distance": 0.25, "threshold": 0.35 }
```

## Detect
`POST /detect` — `file`

```json
{ "faces": [ { "bbox": {...}, "det_score": 0.99 } ] }
```

---

## Enroll (HRD)
`POST /enroll`

| Field | Type | Notes |
|---|---|---|
| tenant_id | string | e.g. `demo` |
| employee_id | int | `employees.id` |
| name | string? | default = nama karyawan |
| file | file | JPEG/PNG |

```json
{
  "stored": true,
  "employee_id": 1,
  "employee_name": "Budi",
  "count": 12,
  "tenant_id": "demo"
}
```

## Verify (absensi)
`POST /verify`

| Field | Type |
|---|---|
| tenant_id | string |
| employee_id | int |
| file | file |
| threshold | float? (default 0.35) |
| min_face_ratio | float? (default 0.15) |
| min_det_score | float? (default 0.7) |

```json
{
  "success": true,
  "verified": true,
  "message": "Verifikasi berhasil, wajah cocok",
  "employee_id": 1,
  "employee_name": "Budi",
  "distance": 0.21,
  "threshold": 0.35,
  "liveness": { "liveness_passed": true }
}
```

## Identify (1:N)
`POST /identify` — `tenant_id`, `file`, `threshold?`

```json
{
  "match": true,
  "employee_id": 1,
  "name": "Budi",
  "distance": 0.21,
  "tenant_id": "demo"
}
```

## List enrollments
`GET /enrollments/{tenant_id}`

## Delete
- `DELETE /enrollments/{tenant_id}/{enrollment_id}`
- `DELETE /enrollments/{tenant_id}/employee/{employee_id}`

## Cache
- `POST /cache/{tenant_id}/invalidate`
- `POST /cache/{tenant_id}/refresh-enrollments`
- `GET /cache/{tenant_id}/status`

---

## Error
```json
{ "detail": "No face detected" }
```
Status: 400 / 401 / 404 / 500
