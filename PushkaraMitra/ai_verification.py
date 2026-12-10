"""Optional YOLO image verification. Requires a task-specific trained weights file.

Set CW_MODEL_PATH to the .pt file. Without it, returns review_required (never fake AI output).
AI findings are suggestions only: staff must still verify every complaint.
"""
import os
import threading
from pathlib import Path

_model = None
_loaded_path = None
_lock = threading.Lock()

# Which detector classes (names in dataset/data.yaml) support which complaint category.
CATEGORY_LABELS = {
    'Road damage': {'pothole'},
    'Garbage / sanitation': {'garbage'},
    'Waterlogging / flooding': {'waterlogging'},
    'Streetlight / electricity': {'damaged_streetlight'},
    'Damaged public toilet': {'damaged_public_facility'},
}


def _load_model():
    """Load (and cache) the model named by CW_MODEL_PATH; read lazily so .env changes apply."""
    global _model, _loaded_path
    path = os.getenv('CW_MODEL_PATH', '').strip()
    if not path or not Path(path).is_file():
        return None
    with _lock:
        if _model is None or _loaded_path != path:
            from ultralytics import YOLO
            _model = YOLO(path)
            _loaded_path = path
    return _model


def verify_image(image_path: str, category: str = None) -> dict:
    """Return a truthful, structured inference result."""
    try:
        model = _load_model()
    except Exception as exc:
        return {'enabled': False, 'status': 'review_required',
                'message': f'Model could not load: {exc}', 'detections': []}
    if model is None:
        return {'enabled': False, 'status': 'review_required',
                'message': 'No trained Pushkara Mitra model configured. Human review required.', 'detections': []}
    try:
        conf = float(os.getenv('CW_CONFIDENCE', '0.25'))
        results = model.predict(source=image_path, conf=conf, verbose=False)
        names = model.names
        detections = []
        for result in results:
            if result.boxes is None:
                continue
            for box in result.boxes:
                cls_id = int(box.cls[0].item())
                detections.append({'label': str(names.get(cls_id, cls_id)),
                                   'confidence': round(float(box.conf[0].item()), 4)})
        detections = sorted(detections, key=lambda d: -d['confidence'])[:30]
        expected = CATEGORY_LABELS.get(category or '')
        matches = None
        if expected is not None:
            matches = any(d['label'] in expected for d in detections)
        if not detections:
            message = 'No known issue detected in the photo. Staff must review.'
        elif matches is False:
            message = 'Detected objects do not match the selected category. Staff must review.'
        else:
            message = 'AI findings are suggestions; staff must verify the complaint.'
        return {'enabled': True, 'status': 'detected' if detections else 'no_detection',
                'matches_category': matches, 'message': message, 'detections': detections}
    except Exception as exc:
        return {'enabled': True, 'status': 'review_required',
                'message': f'Inference failed: {exc}', 'detections': []}
