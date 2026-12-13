"""
Creative reader module for campaign budget agent.
Analyzes creative assets (images, videos, copy) and video segment metrics.
Uses multimodal LLM when available with disk caching per ad_id.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from config import Config
from llm_client import LLMClient, QuotaExceeded, extract_json_object
from local_vision import describe_image_local, describe_video_local


def _as_text(value: Any, limit: int = 900) -> Optional[str]:
    """Normalize a model field (string, list, or nested object) into readable text."""
    def render(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, str):
            return v.strip()
        if isinstance(v, (int, float, bool)):
            return str(v)
        if isinstance(v, dict):
            chunks = []
            for key, sub in v.items():
                text = render(sub)
                if text:
                    chunks.append(f"{key}: {text}")
            return ", ".join(chunks)
        if isinstance(v, (list, tuple)):
            return ", ".join(part for part in (render(sub) for sub in v) if part)
        return str(v)

    text = render(value).strip()
    if not text:
        return None
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "..."
    return text


def _as_str_list(value: Any) -> Optional[List[str]]:
    """Normalize a people/entity field into a list of strings."""
    if value is None:
        return None
    if isinstance(value, str):
        return [value.strip()] if value.strip() else None
    if isinstance(value, (list, tuple)):
        items = [str(v).strip() for v in value if str(v).strip()]
        return items or None
    return [str(value)]


class ImageAnalysis(BaseModel):
    """Analysis of an image creative."""
    product: Optional[str] = None
    people: Optional[List[str]] = None
    offer: Optional[str] = None
    headline: Optional[str] = None
    cta: Optional[str] = None
    visual_details: Optional[str] = None
    text_on_image: Optional[str] = None
    dimensions: Optional[str] = None
    source_id: str


class VideoSegmentInsight(BaseModel):
    """Computed engagement stats for a video segment."""
    segment_report_id: str
    start_ms: int
    end_ms: int
    timestamp_label: str
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int
    cta_clicks_per_100_starts: Optional[float] = None


class VideoAnalysis(BaseModel):
    """Analysis of a video creative."""
    frames: List[Dict[str, Any]] = Field(default_factory=list)
    segments: List[VideoSegmentInsight] = Field(default_factory=list)
    opening_segment: Optional[VideoSegmentInsight] = None
    best_cta_segment: Optional[VideoSegmentInsight] = None
    audio_transcript: Optional[str] = None
    scenes: List[Dict[str, Any]] = Field(default_factory=list)
    summary: Optional[str] = None
    source_id: str


def format_ms_range(start_ms: int, end_ms: int) -> str:
    """Format millisecond range as MM:SS–MM:SS (with fractional tenths if non-integer seconds)."""
    def _fmt(ms: int) -> str:
        total_sec = ms / 1000.0
        mins = int(total_sec // 60)
        secs = total_sec - mins * 60
        if abs(secs - round(secs)) < 1e-6:
            return f"{mins:02d}:{int(round(secs)):02d}"
        return f"{mins:02d}:{secs:04.1f}"
    return f"{_fmt(start_ms)}–{_fmt(end_ms)}"


class CreativeReader:
    """Analyzes creative assets using metadata, video segment metrics, and multimodal LLM when available."""

    def __init__(self, dataset_path: Path, use_vision: bool = True):
        self.dataset_path = dataset_path
        self.media_path = dataset_path / "media"
        self.use_vision = use_vision
        self.vision_client: Optional[LLMClient] = None
        self._gemini_disabled = False
        self._gemini_calls = 0
        try:
            self._gemini_budget = max(0, int(os.getenv("VISION_MAX_CALLS", "18")))
        except ValueError:
            self._gemini_budget = 18

        if use_vision:
            try:
                client = LLMClient(
                    provider=Config.VISION_MODEL_PROVIDER,
                    model=Config.VISION_MODEL_NAME,
                    require_api_key=False,
                )
                if not client.dry_run:
                    self.vision_client = client
                else:
                    self.use_vision = False
            except Exception as e:
                print(f"Warning: Could not initialize vision client: {e}")
                self.use_vision = False

    def _gemini_allowed(self) -> bool:
        return bool(
            self.use_vision
            and self.vision_client
            and not self._gemini_disabled
            and self._gemini_calls < self._gemini_budget
        )

    def _disable_gemini(self, reason: str) -> None:
        if not self._gemini_disabled:
            self._gemini_disabled = True
            print(f"Info: cloud vision unavailable ({reason}); falling back to local OCR/caption inspection.")

    def _media_digest(self, path: Path) -> str:
        digest = hashlib.sha1()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()[:16]

    def _load_local_cache(self, key: str) -> Optional[Dict[str, Any]]:
        cache_file = Config.ensure_cache_dir() / f"local_{key}.json"
        if cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                return None
            from local_vision import LOCAL_STATS

            LOCAL_STATS["cache_hits"] += 1
            return data
        return None

    def _save_local_cache(self, key: str, data: Dict[str, Any]) -> None:
        cache_file = Config.ensure_cache_dir() / f"local_{key}.json"
        cache_file.write_text(json.dumps(data), encoding="utf-8")

    def _resolve_media_file(self, media_path: Optional[str]) -> Optional[Path]:
        if not media_path:
            return None
        p = self.dataset_path / media_path
        if p.exists():
            return p
        p2 = self.media_path / media_path
        if p2.exists():
            return p2
        return None

    def _load_media_cache(self, ad_id: str) -> Optional[Dict[str, Any]]:
        cache_file = Config.ensure_cache_dir() / f"creative_{ad_id}.json"
        if cache_file.exists():
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                return None
        return None

    def _save_media_cache(self, ad_id: str, data: Dict[str, Any]) -> None:
        cache_file = Config.ensure_cache_dir() / f"creative_{ad_id}.json"
        cache_file.write_text(json.dumps(data), encoding="utf-8")

    def analyze_image(self, ad_id: str, media_path: str, ad_copy: str = "", cta: str = "") -> ImageAnalysis:
        """Analyze an image creative (metadata + optional vision inspection)."""
        resolved = self._resolve_media_file(media_path)
        dims = None
        if resolved and resolved.exists():
            try:
                from PIL import Image
                with Image.open(resolved) as im:
                    dims = f"{im.width}x{im.height}"
            except Exception:
                pass

        cached = self._load_media_cache(ad_id)
        if cached:
            return ImageAnalysis(source_id=ad_id, dimensions=dims, **cached)

        if self._gemini_allowed() and resolved and resolved.exists():
            try:
                prompt = (
                    f"Inspect this ad image (ad_id={ad_id}). Ad copy: {ad_copy!r}. CTA: {cta!r}.\n"
                    "Return strict JSON with keys: product, people (list of strings or null), "
                    "offer, headline, text_on_image, visual_details (describe exact colors, objects, "
                    "cup/product count, legible labels, hand/person holding product, finish, cutouts, etc.)."
                )
                self._gemini_calls += 1
                resp = self.vision_client.call_with_media(prompt, resolved, max_tokens=900, temperature=0.1)
                try:
                    parsed = extract_json_object(resp.content)
                except Exception:
                    # A very text-heavy creative can exceed the first cap; retry once with headroom.
                    self._gemini_calls += 1
                    resp = self.vision_client.call_with_media(prompt, resolved, max_tokens=1600, temperature=0.1)
                    parsed = extract_json_object(resp.content)
                data = {
                    "product": _as_text(parsed.get("product"), 200),
                    "people": _as_str_list(parsed.get("people")),
                    "offer": _as_text(parsed.get("offer"), 300),
                    "headline": _as_text(parsed.get("headline"), 300),
                    "cta": cta or _as_text(parsed.get("cta"), 100),
                    "text_on_image": _as_text(parsed.get("text_on_image"), 600),
                    "visual_details": _as_text(parsed.get("visual_details"), 900),
                    "source": "gemini",
                }
                self._save_media_cache(ad_id, data)
                payload = {k: v for k, v in data.items() if k != "source"}
                return ImageAnalysis(source_id=ad_id, dimensions=dims, **payload)
            except QuotaExceeded as exc:
                self._disable_gemini(str(exc))
            except Exception as e:
                print(f"Warning: Cloud vision failed for image {ad_id}: {type(e).__name__}: {e}")

        if self.use_vision and resolved and resolved.exists():
            key = f"image_{self._media_digest(resolved)}"
            local = self._load_local_cache(key)
            if local is None:
                try:
                    local = describe_image_local(resolved)
                except Exception as e:
                    print(f"Warning: Local inspection failed for image {ad_id}: {type(e).__name__}: {e}")
                    local = {}
                if local:
                    self._save_local_cache(key, local)
            if local:
                return ImageAnalysis(
                    source_id=ad_id,
                    dimensions=local.get("dimensions") or dims,
                    cta=cta or None,
                    text_on_image=local.get("text_on_image"),
                    visual_details=local.get("visual_details"),
                )

        return ImageAnalysis(
            source_id=ad_id,
            cta=cta or None,
            dimensions=dims,
        )

    def analyze_video(
        self,
        ad_id: str,
        media_path: str,
        video_segment_metrics: List[Dict],
        ad_copy: str = "",
        cta: str = "",
    ) -> VideoAnalysis:
        """Analyze a video creative using segment metrics + optional multimodal video inspection."""
        frames = []
        insights: List[VideoSegmentInsight] = []
        for seg in sorted(video_segment_metrics, key=lambda s: (s.get("segment_start_ms", 0), s.get("segment_end_ms", 0))):
            start_ms = seg.get("segment_start_ms", 0)
            end_ms = seg.get("segment_end_ms", 0)
            starts = seg.get("playbacks_at_start") or 0
            ends = seg.get("playbacks_at_end") or 0
            clicks = seg.get("cta_clicks") or 0
            rate = round((clicks / starts) * 100, 2) if starts > 0 else None
            ts_label = format_ms_range(start_ms, end_ms)

            frames.append({
                "segment_report_id": seg.get("segment_report_id"),
                "start_ms": start_ms,
                "end_ms": end_ms,
                "timestamp": ts_label,
                "playbacks_at_start": starts,
                "playbacks_at_end": ends,
                "cta_clicks": clicks,
                "cta_clicks_per_100_starts": rate,
            })
            insights.append(VideoSegmentInsight(
                segment_report_id=seg.get("segment_report_id", ""),
                start_ms=start_ms,
                end_ms=end_ms,
                timestamp_label=ts_label,
                playbacks_at_start=starts,
                playbacks_at_end=ends,
                cta_clicks=clicks,
                cta_clicks_per_100_starts=rate,
            ))

        opening = insights[0] if insights else None
        best_cta = max(
            (s for s in insights if s.cta_clicks_per_100_starts is not None),
            key=lambda s: (s.cta_clicks_per_100_starts, s.cta_clicks),
            default=None,
        )

        scenes: List[Dict[str, Any]] = []
        audio_transcript: Optional[str] = None
        summary: Optional[str] = None

        cached = self._load_media_cache(ad_id)
        if cached:
            scenes = cached.get("scenes", [])
            audio_transcript = cached.get("audio_transcript")
            summary = cached.get("summary")
        elif self._gemini_allowed() and Config.VISION_MODEL_PROVIDER == "gemini":
            resolved = self._resolve_media_file(media_path)
            if resolved and resolved.exists():
                try:
                    seg_desc = ", ".join(s.timestamp_label for s in insights) or "00:00–end"
                    prompt = (
                        f"Inspect this ad video (ad_id={ad_id}). Ad copy: {ad_copy!r}. CTA: {cta!r}.\n"
                        f"Use these exact engagement-segment timestamps for your scenes: {seg_desc}. "
                        "For each window, describe only what is visible or audible in it: opening second, "
                        "on-screen text, product shots, legible labels/wrappers, and spoken/audio cues.\n"
                        "Return strict JSON: {\"summary\": \"...\", \"audio_transcript\": \"...\", "
                        "\"scenes\": [{\"timestamp\": \"MM:SS-MM:SS\", \"visual\": \"...\", \"on_screen_text\": \"...\"}]}"
                    )
                    self._gemini_calls += 1
                    resp = self.vision_client.call_with_media(prompt, resolved, max_tokens=2048, temperature=0.1)
                    try:
                        parsed = extract_json_object(resp.content)
                    except Exception:
                        self._gemini_calls += 1
                        resp = self.vision_client.call_with_media(prompt, resolved, max_tokens=3200, temperature=0.1)
                        parsed = extract_json_object(resp.content)
                    raw_scenes = parsed.get("scenes") or []
                    if isinstance(raw_scenes, dict):
                        raw_scenes = [raw_scenes]
                    if not isinstance(raw_scenes, list):
                        raw_scenes = []
                    scenes = [s for s in raw_scenes if isinstance(s, dict)]
                    audio_transcript = _as_text(parsed.get("audio_transcript"), 1200)
                    summary = _as_text(parsed.get("summary"), 600)
                    self._save_media_cache(ad_id, {
                        "scenes": scenes,
                        "audio_transcript": audio_transcript,
                        "summary": summary,
                    })
                except QuotaExceeded as exc:
                    self._disable_gemini(str(exc))
                except Exception as e:
                    print(f"Warning: Cloud video analysis failed for {ad_id}: {type(e).__name__}: {e}")

        if not scenes and self.use_vision:
            resolved = self._resolve_media_file(media_path)
            if resolved and resolved.exists():
                windows: List[tuple] = []
                for candidate in (opening, best_cta, insights[-1] if insights else None):
                    if candidate is None:
                        continue
                    window = (candidate.start_ms, candidate.end_ms)
                    if window not in windows:
                        windows.append(window)
                if not windows:
                    windows = [(0, 2000)]
                window_key = hashlib.sha1(json.dumps(windows).encode("utf-8")).hexdigest()[:8]
                key = f"video_{self._media_digest(resolved)}_{window_key}"
                local = self._load_local_cache(key)
                if local is None:
                    try:
                        local = describe_video_local(resolved, windows)
                    except Exception as e:
                        print(f"Warning: Local video inspection failed for {ad_id}: {type(e).__name__}: {e}")
                        local = {}
                    if local:
                        self._save_local_cache(key, local)
                if local:
                    scenes = local.get("scenes") or []
                    summary = local.get("summary")
                    audio_transcript = local.get("audio_transcript")

        return VideoAnalysis(
            source_id=ad_id,
            frames=frames,
            segments=insights,
            opening_segment=opening,
            best_cta_segment=best_cta,
            audio_transcript=audio_transcript,
            scenes=scenes,
            summary=summary,
        )

    def analyze_copy(self, ad_copy: str, cta: str) -> Dict[str, Any]:
        """Analyze ad copy sentences and CTA deterministically."""
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", (ad_copy or "").strip()) if s.strip()]
        return {
            "headline": sentences[0] if sentences else (ad_copy[:100] if ad_copy else None),
            "sentences": sentences,
            "full_copy": ad_copy,
            "cta": cta,
        }

    def analyze_ad(self, ad: Dict, video_segments: Optional[List[Dict]] = None) -> Dict[str, Any]:
        """Analyze any ad (copy + image/video)."""
        ad_id = ad["ad_id"]
        media = ad.get("media_path") or ""
        ad_copy = ad.get("ad_copy") or ""
        cta = ad.get("cta") or ""

        copy_info = self.analyze_copy(ad_copy, cta)
        result: Dict[str, Any] = {
            "ad_id": ad_id,
            "ad_source": ad.get("ad_source"),
            "brand": ad.get("brand"),
            "media_path": media,
            "copy": copy_info,
            "media_type": "text",
            "media_analysis": None,
        }
        lower = media.lower()
        if lower.endswith((".jpg", ".jpeg", ".png", ".gif")):
            result["media_type"] = "image"
            result["media_analysis"] = self.analyze_image(ad_id, media, ad_copy, cta).model_dump()
        elif lower.endswith((".mp4", ".mov", ".avi")):
            result["media_type"] = "video"
            result["media_analysis"] = self.analyze_video(
                ad_id, media, video_segments or [], ad_copy, cta
            ).model_dump()
        return result
