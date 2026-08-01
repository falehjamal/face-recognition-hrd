import math
from typing import Dict, List, Tuple

import insightface
import numpy as np

_model = None


def _prepare_model(ctx_id: int):
    model = insightface.app.FaceAnalysis(name="buffalo_l")
    model.prepare(ctx_id=ctx_id, det_size=(640, 640))
    return model


def _ensure_model():
    global _model
    if _model is not None:
        return
    try:
        _model = _prepare_model(ctx_id=0)
    except Exception:
        _model = _prepare_model(ctx_id=-1)


def detect_faces(image: np.ndarray) -> List[Dict[str, object]]:
    _ensure_model()
    faces = _model.get(image)
    results: List[Dict[str, object]] = []
    for f in faces:
        box = f.bbox.astype(int).tolist()
        results.append(
            {
                "bbox": {"left": box[0], "top": box[1], "right": box[2], "bottom": box[3]},
                "kps": f.kps.astype(float).tolist(),
                "det_score": float(f.det_score),
            }
        )
    return results


def encode_face(image: np.ndarray) -> Tuple[List[float], Dict[str, object]]:
    _ensure_model()
    faces = _model.get(image)
    if len(faces) == 0:
        raise ValueError("No face detected")
    faces = sorted(
        faces,
        key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]),
        reverse=True,
    )
    face = faces[0]
    emb = face.normed_embedding
    meta = {
        "bbox": face.bbox.astype(int).tolist(),
        "kps": face.kps.astype(float).tolist(),
        "det_score": float(face.det_score),
    }
    return emb.astype(float).tolist(), meta


def cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(1.0 - np.dot(a, b))


def best_match(source_emb: List[float], gallery: List[Dict[str, object]]) -> Dict[str, object]:
    src = np.array(source_emb, dtype=float)
    best = {"name": None, "distance": math.inf}
    for rec in gallery:
        dist = cosine_distance(src, np.array(rec["encoding"], dtype=float))
        if dist < best["distance"]:
            best = {"name": rec["name"], "distance": dist}
    return best
