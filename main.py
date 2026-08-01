"""
Face Recognition Service for HRD (stancl/tenancy).

Integrates with Laravel HRD:
- tenant_id: string (e.g. "demo")
- employee_id: employees.id in tenant DB
- DB: hrd_central + hrd_tenant_{id}
"""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from models.recognition_request import FaceCompareRequest
from services import enrollment, recognition
from services.config import settings
from services.database import tenant_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    await tenant_manager.initialize()
    yield
    await tenant_manager.close()


app = FastAPI(
    title="Face Recognition HRD",
    description="Multi-tenant face recognition for Laravel HRD (InsightFace + Redis)",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """If API_KEY is set in .env, require matching X-API-Key header."""
    expected = (settings.API_KEY or "").strip()
    if not expected:
        return
    if not x_api_key or x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


# =========================================
# Basic Face Operations (no DB)
# =========================================


@app.post("/encode", dependencies=[Depends(require_api_key)])
async def encode(file: UploadFile = File(...)):
    encoding = await recognition.encode_image(file)
    return {"encoding": encoding}


@app.post("/compare", dependencies=[Depends(require_api_key)])
async def compare(
    file: UploadFile = File(...),
    payload: FaceCompareRequest = Depends(FaceCompareRequest.as_form),
):
    return await recognition.compare_face(file, payload.encoding, payload.threshold)


@app.post("/detect", dependencies=[Depends(require_api_key)])
async def detect(file: UploadFile = File(...)):
    faces = await recognition.detect_faces(file)
    return {"faces": faces}


# =========================================
# HRD Tenant Operations
# =========================================


@app.post("/enroll", dependencies=[Depends(require_api_key)])
async def enroll(
    tenant_id: str = Form(..., description="Tenant ID string, e.g. demo"),
    employee_id: int = Form(..., description="employees.id in tenant DB"),
    name: str | None = Form(None, description="Optional label; defaults to employee name"),
    file: UploadFile = File(...),
):
    """Register / replace face template for an employee."""
    return await enrollment.enroll_face(tenant_id, employee_id, name, file)


@app.post("/identify", dependencies=[Depends(require_api_key)])
async def identify(
    tenant_id: str = Form(...),
    file: UploadFile = File(...),
    threshold: float = Form(recognition.DEFAULT_THRESHOLD),
):
    """1:N search within a tenant."""
    return await enrollment.identify_face(tenant_id, file, threshold)


@app.post("/verify", dependencies=[Depends(require_api_key)])
async def verify(
    tenant_id: str = Form(...),
    employee_id: int = Form(...),
    file: UploadFile = File(...),
    threshold: float = Form(recognition.DEFAULT_THRESHOLD),
    min_face_ratio: float = Form(0.15),
    min_det_score: float = Form(0.7),
):
    """
    1:1 verify for attendance.

    Laravel sends tenant_id + employee_id + photo after GPS check.
    """
    return await enrollment.verify_employee(
        tenant_id,
        employee_id,
        file,
        threshold,
        min_face_ratio,
        min_det_score,
    )


@app.get("/enrollments/{tenant_id}", dependencies=[Depends(require_api_key)])
async def get_enrollments(tenant_id: str):
    data = await enrollment.list_enrollments(tenant_id)
    return {"enrollments": data, "tenant_id": tenant_id}


@app.delete(
    "/enrollments/{tenant_id}/{enrollment_id}",
    dependencies=[Depends(require_api_key)],
)
async def delete_enrollment_by_id(tenant_id: str, enrollment_id: int):
    return await enrollment.delete_enrollment(tenant_id, enrollment_id)


@app.delete(
    "/enrollments/{tenant_id}/employee/{employee_id}",
    dependencies=[Depends(require_api_key)],
)
async def delete_enrollment_by_employee(tenant_id: str, employee_id: int):
    return await enrollment.delete_enrollment_by_employee(tenant_id, employee_id)


# =========================================
# Cache
# =========================================


@app.post("/cache/{tenant_id}/invalidate", dependencies=[Depends(require_api_key)])
async def invalidate_cache(tenant_id: str):
    return await tenant_manager.invalidate_all_tenant_cache(tenant_id)


@app.post(
    "/cache/{tenant_id}/refresh-enrollments",
    dependencies=[Depends(require_api_key)],
)
async def refresh_enrollment_cache(tenant_id: str):
    await tenant_manager.invalidate_enrollment_cache(tenant_id)
    enrollments = await tenant_manager.get_enrollments(tenant_id)
    return {
        "cache_refreshed": True,
        "tenant_id": tenant_id,
        "enrollment_count": len(enrollments),
    }


@app.get("/cache/{tenant_id}/status", dependencies=[Depends(require_api_key)])
async def cache_status(tenant_id: str):
    return await tenant_manager.get_cache_status(tenant_id)


# =========================================
# Health
# =========================================


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "version": "1.0.0",
        "service": "face-recognition-hrd",
        "tenancy_prefix": settings.TENANCY_DATABASE_PREFIX,
    }
