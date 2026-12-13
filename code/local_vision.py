"""
Quota-free local creative inspection.

Uses OCR (rapidocr-onnxruntime) to read exact on-image copy, OpenCV to derive
palette/size facts, and an optional local caption model (BLIP) to describe the
visual. This lets every image and video be inspected even when the cloud vision
quota is unavailable, while a cloud model remains the preferred provider.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_COLOR_REFS: Dict[str, Tuple[int, int, int]] = {
    "red": (220, 30, 30),
    "orange": (240, 140, 30),
    "yellow": (240, 220, 40),
    "green": (40, 160, 60),
    "blue": (40, 90, 220),
    "purple": (140, 60, 180),
    "pink": (240, 130, 180),
    "brown": (120, 70, 30),
    "black": (25, 25, 25),
    "white": (245, 245, 245),
    "gray": (140, 140, 140),
    "beige": (220, 200, 160),
}

# Process-wide counters so the usage report can state what was inspected locally.
LOCAL_STATS = {"images": 0, "videos": 0, "frames": 0, "cache_hits": 0}

_ocr_engine = None
_ocr_lock = threading.Lock()

_caption_processor = None
_caption_model = None
_caption_state = "unloaded"  # unloaded | ready | failed
_caption_lock = threading.Lock()


def _ocr():
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                from rapidocr_onnxruntime import RapidOCR
                _ocr_engine = RapidOCR()
    return _ocr_engine


def _captioner():
    """Load BLIP once when enabled. Off by default: ad captions were slow and degenerate."""
    if os.getenv("LOCAL_CAPTION", "0") != "1":
        return None
    global _caption_processor, _caption_model, _caption_state
    if _caption_state == "ready":
        return _caption_processor, _caption_model
    if _caption_state == "failed":
        return None
    with _caption_lock:
        if _caption_state == "unloaded":
            try:
                import torch  # noqa: F401
                from transformers import BlipForConditionalGeneration, BlipProcessor

                model_id = os.getenv("LOCAL_CAPTION_MODEL", "Salesforce/blip-image-captioning-base")
                _caption_processor = BlipProcessor.from_pretrained(model_id)
                _caption_model = BlipForConditionalGeneration.from_pretrained(model_id)
                _caption_model.eval()
                _caption_state = "ready"
            except Exception as exc:  # pragma: no cover - depends on local models
                print(f"Info: local caption model unavailable ({type(exc).__name__}); using OCR + palette only.")
                _caption_state = "failed"
    return (_caption_processor, _caption_model) if _caption_state == "ready" else None


def _color_name(rgb: Sequence[int]) -> str:
    best, best_dist = "gray", 1e18
    for name, ref in _COLOR_REFS.items():
        dist = sum((int(a) - int(b)) ** 2 for a, b in zip(rgb, ref))
        if dist < best_dist:
            best, best_dist = name, dist
    return best


def _palette(image_bgr, k: int = 3) -> List[str]:
    import cv2
    import numpy as np

    small = cv2.resize(image_bgr, (64, 64), interpolation=cv2.INTER_AREA).reshape(-1, 3).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
    _, labels, centers = cv2.kmeans(small, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.flatten(), minlength=k)
    return [_color_name(centers[i][::-1]) for i in np.argsort(-counts)]


def _ocr_blocks(image_bgr) -> List[Dict[str, Any]]:
    """Run OCR and return text blocks with normalized positions, in reading order."""
    try:
        result, _ = _ocr()(image_bgr)
    except Exception:
        return []
    if not result:
        return []
    height, width = image_bgr.shape[:2]
    blocks: List[Dict[str, Any]] = []
    for item in result:
        try:
            box, text, score = item[0], item[1], item[2]
        except Exception:
            continue
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not text:
            continue
        ys = [float(point[1]) for point in box]
        xs = [float(point[0]) for point in box]
        blocks.append({
            "text": text,
            "score": round(float(score), 3),
            "y": round(min(ys) / max(height, 1), 3),
            "x": round(min(xs) / max(width, 1), 3),
        })
    blocks.sort(key=lambda b: (round(b["y"], 1), b["x"]))
    deduped: List[Dict[str, Any]] = []
    for block in blocks:
        if deduped and deduped[-1]["text"].lower() == block["text"].lower():
            continue
        deduped.append(block)
    return deduped


def _normalize_spacing(text: str) -> str:
    """Repair OCR's lost word breaks conservatively (never inside short tokens)."""
    # "FromAPI" -> "From API"; "APIsprawl" -> "API sprawl"; "CalicoCritters" -> "Calico Critters";
    # "AT&Tunlimited" -> "AT&T unlimited".
    text = re.sub(r"([a-z])([A-Z]{2,})", r"\1 \2", text)
    text = re.sub(r"([A-Z]{2,})([a-z]{4,})", r"\1 \2", text)
    text = re.sub(r"(?<=[a-z])([A-Z])(?=[a-z]{4,})", r" \1", text)
    text = re.sub(r"&([A-Z])(?=[a-z]{4,})", r"&\1 ", text)

    tokens: List[str] = []
    for token in text.split():
        core = token.strip(".,;:!?()[]'\"")
        letters = [ch for ch in core if ch.isalpha()]
        lower_ratio = sum(ch.islower() for ch in letters) / len(letters) if letters else 0.0
        if len(core) >= 8 and core.isalpha() and lower_ratio >= 0.85:
            try:
                import wordninja
                parts = wordninja.split(core)
                short = sum(1 for part in parts if len(part) <= 2)
                if len(parts) > 1 and short <= max(1, len(parts) // 3):
                    token = token.replace(core, " ".join(parts))
            except Exception:
                pass
        tokens.append(token)
    return " ".join(tokens)


def _join_blocks(blocks: List[Dict[str, Any]], limit: int = 600) -> Optional[str]:
    text = " ".join(block["text"] for block in blocks).strip()
    if not text:
        return None
    text = _normalize_spacing(text)
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:") + "..."
    return text


def _caption(image_rgb) -> Optional[str]:
    captioner = _captioner()
    if not captioner:
        return None
    processor, model = captioner
    try:
        import torch
        from PIL import Image

        image = Image.fromarray(image_rgb)
        inputs = processor(image, return_tensors="pt")
        with torch.no_grad():
            output = model.generate(**inputs, max_new_tokens=40)
        text = processor.decode(output[0], skip_special_tokens=True).strip()
        return text or None
    except Exception:
        return None


def _layout_notes(blocks: List[Dict[str, Any]], edge_density: float) -> List[str]:
    """Describe where text sits and how busy the layout is, from real measurements."""
    notes: List[str] = []
    if blocks:
        top_block = min(blocks, key=lambda b: (b["y"], b["x"]))
        bottom_block = max(blocks, key=lambda b: (b["y"], -b["x"]))
        vertical = "top" if top_block["y"] < 0.33 else ("middle" if top_block["y"] < 0.66 else "bottom")
        horizontal = "left" if top_block["x"] < 0.33 else ("center" if top_block["x"] < 0.66 else "right")
        notes.append(f"top text sits {vertical}-{horizontal}")
        if len(blocks) > 1:
            notes.append(f"bottom text sits {'bottom' if bottom_block['y'] > 0.66 else 'middle'}")
    notes.append("busy layout" if edge_density > 0.08 else "clean layout")
    return notes


def describe_image_local(path: Path) -> Dict[str, Any]:
    """Inspect a still image: OCR text, palette, layout facts, and dimensions."""
    import cv2
    import numpy as np

    image = cv2.imread(str(path))
    if image is None:
        return {}
    LOCAL_STATS["images"] += 1
    height, width = image.shape[:2]
    blocks = _ocr_blocks(image)
    palette = _palette(image)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edge_density = float(np.count_nonzero(cv2.Canny(gray, 80, 160)) / gray.size)
    caption = _caption(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))

    details: List[str] = []
    if caption:
        details.append(caption)
    details.append(f"dominant colors {palette[0]} and {palette[1]}")
    if blocks:
        details.append(f"{len(blocks)} text elements")
    details.extend(_layout_notes(blocks, edge_density))

    return {
        "dimensions": f"{width}x{height}",
        "text_on_image": _join_blocks(blocks),
        "text_blocks": blocks[:12],
        "visual": caption,
        "palette": palette,
        "visual_details": "; ".join(details),
    }


def _fmt_seconds(ms: int) -> str:
    total = ms / 1000.0
    minutes = int(total // 60)
    seconds = total - minutes * 60
    if abs(seconds - round(seconds)) < 1e-6:
        return f"{minutes:02d}:{int(round(seconds)):02d}"
    return f"{minutes:02d}:{seconds:04.1f}"


def _fmt_range(start_ms: int, end_ms: int) -> str:
    return f"{_fmt_seconds(start_ms)}–{_fmt_seconds(end_ms)}"


def _read_frame(capture, position_ms: int):
    capture.set(0, position_ms)  # CAP_PROP_POS_MSEC is 0
    ok, frame = capture.read()
    return frame if ok else None


def describe_video_local(path: Path, windows: Sequence[Tuple[int, int]], max_frames: int = 3) -> Dict[str, Any]:
    """Inspect selected windows of a video: one frame per window, OCR + caption."""
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return {}
    LOCAL_STATS["videos"] += 1
    try:
        fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration_ms = int((frame_count / fps) * 1000) if fps else 0

        chosen: List[Tuple[int, int]] = []
        for start_ms, end_ms in windows:
            start_ms = max(0, int(start_ms))
            end_ms = max(start_ms + 200, int(end_ms))
            if duration_ms and start_ms > duration_ms:
                continue
            chosen.append((start_ms, end_ms))
            if len(chosen) >= max_frames:
                break

        scenes: List[Dict[str, Any]] = []
        summaries: List[str] = []
        for start_ms, end_ms in chosen:
            offset = max(150, int((end_ms - start_ms) * 0.3))
            position = start_ms + offset
            if duration_ms:
                position = min(position, max(0, duration_ms - 50))
            frame = _read_frame(capture, position)
            if frame is None:
                continue
            LOCAL_STATS["frames"] += 1
            blocks = _ocr_blocks(frame)
            palette = _palette(frame)
            caption = _caption(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            visual = caption or f"frame dominated by {palette[0]} and {palette[1]} tones"
            scenes.append({
                "timestamp": _fmt_range(start_ms, end_ms),
                "visual": visual,
                "on_screen_text": _join_blocks(blocks, limit=220),
                "palette": palette,
            })
            if visual and visual not in summaries:
                summaries.append(visual)
        return {
            "scenes": scenes,
            "summary": " ".join(summaries[:3]) or None,
            "audio_transcript": None,
        }
    finally:
        capture.release()
