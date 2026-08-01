"""
Face enrollment / verify / identify for HRD employees.
"""

from typing import Dict, List, Optional

import cv2
import numpy as np
from fastapi import HTTPException, UploadFile

from services import recognition
from services.database import tenant_manager


def _ensure_single_face_encoding(encoding: List[float]) -> List[float]:
    if len(encoding) != 512:
        raise HTTPException(
            status_code=500,
            detail=f"Encoding length mismatch; expected 512-d ArcFace, got {len(encoding)}",
        )
    return encoding


async def enroll_face(
    tenant_id: str,
    employee_id: int,
    name: Optional[str],
    file: UploadFile,
) -> Dict[str, object]:
    config = await tenant_manager.get_tenant_config(tenant_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_id}' not found or inactive")

    employee = await tenant_manager.get_employee(tenant_id, employee_id)
    if not employee:
        raise HTTPException(status_code=404, detail=f"Employee {employee_id} not found")
    if employee.get("status") != "active":
        raise HTTPException(status_code=400, detail=f"Employee {employee_id} is not active")

    label = (name or "").strip() or employee["name"]

    encoding = await recognition.encode_image(file)
    validated_encoding = _ensure_single_face_encoding(encoding)

    result = await tenant_manager.add_enrollment(
        tenant_id=tenant_id,
        employee_id=employee_id,
        label=label,
        face_encoding=validated_encoding,
    )

    enrollments = await tenant_manager.get_enrollments(tenant_id)

    return {
        "stored": True,
        "enrollment": result,
        "count": len(enrollments),
        "tenant_id": tenant_id,
        "employee_id": employee_id,
        "employee_name": employee["name"],
    }


async def identify_face(
    tenant_id: str,
    file: UploadFile,
    threshold: float = recognition.DEFAULT_THRESHOLD,
) -> Dict[str, object]:
    config = await tenant_manager.get_tenant_config(tenant_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_id}' not found or inactive")

    enrollments = await tenant_manager.get_enrollments(tenant_id)
    if not enrollments:
        raise HTTPException(
            status_code=404,
            detail=f"No face enrollments for tenant '{tenant_id}'",
        )

    encoding, bbox = await recognition.encode_image_with_box(file)
    source = np.array(encoding, dtype=float)

    best_match: Optional[Dict] = None
    best_distance: float = float("inf")
    skipped = 0

    for enrollment in enrollments:
        target = np.array(enrollment["encoding"], dtype=float)
        if len(target) != len(source):
            skipped += 1
            continue
        distance = float(1.0 - float(np.dot(source, target)))
        if distance < best_distance:
            best_distance = distance
            best_match = enrollment

    if best_distance == float("inf"):
        if skipped:
            raise HTTPException(
                status_code=400,
                detail="No compatible enrollments. Re-enroll faces using current model (512-d).",
            )
        raise HTTPException(
            status_code=404,
            detail=f"No face enrollments for tenant '{tenant_id}'",
        )

    return {
        "match": best_distance <= threshold,
        "name": best_match["label"] if best_match else None,
        "employee_id": best_match["employee_id"] if best_match else None,
        "enrollment_id": best_match["id"] if best_match else None,
        "distance": best_distance,
        "threshold": threshold,
        "count": len(enrollments),
        "bbox": bbox,
        "tenant_id": tenant_id,
    }


async def verify_employee(
    tenant_id: str,
    employee_id: int,
    file: UploadFile,
    threshold: float = recognition.DEFAULT_THRESHOLD,
    min_face_ratio: float = 0.15,
    min_det_score: float = 0.7,
) -> Dict[str, object]:
    """Verify face for attendance (1:1 against enrolled employee)."""
    config = await tenant_manager.get_tenant_config(tenant_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_id}' not found or inactive")

    enrollment = await tenant_manager.get_employee_enrollment(tenant_id, employee_id)
    if not enrollment:
        return {
            "success": False,
            "verified": False,
            "message": f"Karyawan {employee_id} belum enroll wajah",
            "tenant_id": tenant_id,
            "employee_id": employee_id,
            "liveness": None,
        }

    data = await file.read()
    if not data:
        return {
            "success": False,
            "verified": False,
            "message": "File gambar kosong",
            "tenant_id": tenant_id,
            "employee_id": employee_id,
            "liveness": None,
        }

    arr = np.frombuffer(data, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        return {
            "success": False,
            "verified": False,
            "message": "Gagal decode gambar",
            "tenant_id": tenant_id,
            "employee_id": employee_id,
            "liveness": None,
        }

    frame_height, frame_width = image.shape[:2]
    await file.seek(0)

    try:
        encoding, bbox = await recognition.encode_image_with_box(file)
    except HTTPException as e:
        return {
            "success": False,
            "verified": False,
            "message": f"Gagal mendeteksi wajah: {e.detail}",
            "tenant_id": tenant_id,
            "employee_id": employee_id,
            "liveness": {"face_detected": False},
        }

    face_width = bbox.get("right", 0) - bbox.get("left", 0)
    face_height = bbox.get("bottom", 0) - bbox.get("top", 0)
    face_ratio = face_width / frame_width if frame_width > 0 else 0
    face_size_ok = face_ratio >= min_face_ratio

    det_score = bbox.get("det_score", 0)
    det_score_ok = det_score >= min_det_score

    liveness = {
        "face_detected": True,
        "face_width": int(face_width),
        "face_height": int(face_height),
        "frame_width": frame_width,
        "frame_height": frame_height,
        "face_ratio": round(face_ratio, 3),
        "min_face_ratio": min_face_ratio,
        "face_size_ok": face_size_ok,
        "det_score": round(det_score, 3),
        "min_det_score": min_det_score,
        "det_score_ok": det_score_ok,
        "liveness_passed": face_size_ok and det_score_ok,
    }

    if not face_size_ok:
        return {
            "success": True,
            "verified": False,
            "message": (
                f"Wajah terlalu jauh! Dekatkan ke kamera "
                f"(saat ini {face_ratio * 100:.1f}%, minimal {min_face_ratio * 100:.0f}%)"
            ),
            "employee_id": employee_id,
            "employee_name": enrollment["label"],
            "bbox": bbox,
            "tenant_id": tenant_id,
            "liveness": liveness,
        }

    if not det_score_ok:
        return {
            "success": True,
            "verified": False,
            "message": (
                f"Kualitas deteksi rendah ({det_score:.2f}). "
                "Pastikan pencahayaan cukup dan wajah terlihat jelas."
            ),
            "employee_id": employee_id,
            "employee_name": enrollment["label"],
            "bbox": bbox,
            "tenant_id": tenant_id,
            "liveness": liveness,
        }

    source = np.array(encoding, dtype=float)
    target = np.array(enrollment["encoding"], dtype=float)

    if len(target) != len(source):
        return {
            "success": False,
            "verified": False,
            "message": "Encoding tidak kompatibel. Karyawan perlu re-enroll wajah.",
            "tenant_id": tenant_id,
            "employee_id": employee_id,
            "liveness": liveness,
        }

    distance = float(1.0 - float(np.dot(source, target)))
    is_match = distance <= threshold

    return {
        "success": True,
        "verified": is_match,
        "message": (
            "Verifikasi berhasil, wajah cocok"
            if is_match
            else "Verifikasi gagal, bukan orang yang sama"
        ),
        "employee_id": employee_id,
        "employee_name": enrollment["label"],
        "enrollment_id": enrollment["id"],
        "distance": distance,
        "threshold": threshold,
        "bbox": bbox,
        "tenant_id": tenant_id,
        "liveness": liveness,
    }


async def list_enrollments(tenant_id: str) -> List[Dict[str, object]]:
    config = await tenant_manager.get_tenant_config(tenant_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_id}' not found or inactive")

    enrollments = await tenant_manager.get_enrollments(tenant_id)
    return [
        {
            "id": e["id"],
            "employee_id": e["employee_id"],
            "name": e["label"],
            "created_at": e["created_at"],
        }
        for e in enrollments
    ]


async def delete_enrollment(tenant_id: str, enrollment_id: int) -> Dict[str, object]:
    deleted = await tenant_manager.delete_enrollment(tenant_id, enrollment_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Enrollment not found")

    enrollments = await tenant_manager.get_enrollments(tenant_id)
    return {
        "deleted": enrollment_id,
        "count": len(enrollments),
        "tenant_id": tenant_id,
    }


async def delete_enrollment_by_employee(tenant_id: str, employee_id: int) -> Dict[str, object]:
    deleted = await tenant_manager.delete_enrollment_by_employee(tenant_id, employee_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Enrollment not found")

    enrollments = await tenant_manager.get_enrollments(tenant_id)
    return {
        "deleted_employee_id": employee_id,
        "count": len(enrollments),
        "tenant_id": tenant_id,
    }
