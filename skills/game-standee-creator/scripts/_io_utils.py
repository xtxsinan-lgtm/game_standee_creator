"""Shared deterministic I/O, JSON, color, font, and image-metric helpers.

All scripts inside `skills/game-standee-creator/scripts/` import this module so
the skill directory remains 100% self-contained when copied or symlinked into
any game project.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zlib
from pathlib import Path
from typing import Any, Iterable, Sequence

import cv2
import numpy as np
from PIL import Image, ImageFont

IMAGE_EXTS: tuple[str, ...] = (".webp", ".png", ".jpg", ".jpeg")
HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def atomic_write_bytes(data: bytes, path: Path) -> None:
    """Atomically write raw bytes to `path` via `<path>.tmp.<pid>` + `os.replace`."""
    ensure_parent(path)
    tmp = Path(f"{path}.tmp.{os.getpid()}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def atomic_write_text(text: str, path: Path, *, encoding: str = "utf-8") -> None:
    """Atomically write UTF-8 text via `<path>.tmp.<pid>` + `os.replace`."""
    atomic_write_bytes(text.encode(encoding), path)


def normalize_format(fmt: str | None, path: Path) -> str:
    raw = (fmt or path.suffix.lstrip(".")).strip().upper()
    if raw in ("JPG", "JPEG"):
        return "JPEG"
    if raw in ("WEBP", "PNG"):
        return raw
    raise ValueError(f"Unsupported image format {raw!r} for {path}; expected WEBP, PNG, or JPEG")


def encode_image_bytes(
    img: Image.Image,
    fmt: str,
    *,
    quality: int = 90,
    method: int = 6,
    lossless: bool = False,
) -> bytes:
    """Encode a Pillow image into deterministic bytes in memory."""
    buf = io.BytesIO()
    f_up = fmt.strip().upper()
    if f_up in ("JPG", "JPEG"):
        out = img.convert("RGB") if img.mode != "RGB" else img
        out.save(buf, format="JPEG", quality=int(quality), optimize=False)
    elif f_up == "WEBP":
        save_img = img if img.mode in ("RGB", "RGBA") else img.convert("RGBA")
        save_img.save(
            buf,
            format="WEBP",
            quality=int(quality),
            method=int(method),
            lossless=bool(lossless),
        )
    elif f_up == "PNG":
        save_img = img if img.mode in ("RGB", "RGBA", "L") else img.convert("RGBA")
        save_img.save(buf, format="PNG", compress_level=6, optimize=False)
    else:
        raise ValueError(f"Unsupported image format {fmt!r}")
    return buf.getvalue()


def atomic_save_image(
    img: Image.Image,
    path: Path,
    *,
    fmt: str | None = None,
    quality: int = 90,
    method: int = 6,
    lossless: bool = False,
) -> bytes:
    """Encode and atomically save `img` to `path`, returning the exact saved bytes."""
    norm_fmt = normalize_format(fmt, path)
    data = encode_image_bytes(img, norm_fmt, quality=quality, method=method, lossless=lossless)
    atomic_write_bytes(data, path)
    return data


def load_json(path: Path, *, reject_duplicates: bool = False) -> Any:
    """Load UTF-8 JSON with fail-loud context and optional duplicate-key rejection."""
    if not path.is_file():
        raise FileNotFoundError(f"JSON file not found: {path}")
    raw = path.read_text(encoding="utf-8")

    def _no_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key {k!r} in {path}")
            out[k] = v
        return out

    try:
        if reject_duplicates:
            return json.loads(raw, object_pairs_hook=_no_dups)
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path} (line {exc.lineno}, col {exc.colno}): {exc.msg}") from exc


def save_json_sorted(data: Any, path: Path) -> None:
    """Atomically write deterministically key-sorted UTF-8 JSON with trailing newline."""
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    atomic_write_text(text, path)


def json_unsorted_paths(obj: Any, prefix: str = "$") -> list[str]:
    """Return JSON paths whose object keys are not in lexicographic sorted order."""
    issues: list[str] = []
    if isinstance(obj, dict):
        keys = list(obj.keys())
        if keys != sorted(keys):
            issues.append(prefix)
        for k, v in obj.items():
            issues.extend(json_unsorted_paths(v, f"{prefix}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            issues.extend(json_unsorted_paths(item, f"{prefix}[{idx}]"))
    return issues


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def det_seed_crc32(key: str) -> int:
    return zlib.crc32(key.encode("utf-8")) & 0xFFFFFFFF


def det_seed_sha256(key: str) -> int:
    return int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:8], "big")


def parse_rgb(value: Any, *, normalized: bool = False) -> np.ndarray:
    """Parse `#RRGGBB` string or 3-element sequence into float32 RGB array."""
    if isinstance(value, str):
        m = HEX_COLOR_RE.match(value.strip())
        if not m:
            raise ValueError(f"Invalid hex color: {value!r}")
        hx = m.group(1)
        arr = np.array([int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)], dtype=np.float32)
    elif isinstance(value, (list, tuple, np.ndarray)) and len(value) == 3:
        arr = np.array([float(value[0]), float(value[1]), float(value[2])], dtype=np.float32)
        if np.any(arr < 0.0) or np.any(arr > 255.0):
            raise ValueError(f"RGB channels out of [0, 255]: {value!r}")
    else:
        raise ValueError(f"Expected '#RRGGBB' or [r, g, b], got {value!r}")
    return (arr / 255.0) if normalized else arr


def parse_size(spec: str) -> tuple[int, int]:
    """Parse `'WxH'` into positive integer tuple `(w, h)`."""
    parts = spec.lower().strip().split("x")
    if len(parts) != 2:
        raise ValueError(f"Invalid size {spec!r}; expected 'WxH' (e.g. '300x400')")
    try:
        w, h = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"Invalid integer dimensions in size {spec!r}") from exc
    if w <= 0 or h <= 0:
        raise ValueError(f"Dimensions must be positive, got {spec!r}")
    return w, h


def smoothstep(x: np.ndarray, edge0: float, edge1: float) -> np.ndarray:
    """Continuous C1 Hermite ramp mapping [edge0, edge1] -> [0, 1]."""
    denom = max(1e-6, float(edge1) - float(edge0))
    t = np.clip((x.astype(np.float32) - float(edge0)) / denom, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def laplacian_variance(rgb_u8: np.ndarray, mask: np.ndarray | None = None) -> float:
    """Return float variance of 2D grayscale Laplacian (full image or masked region)."""
    gray = rgb_u8.astype(np.float32).mean(axis=-1)
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    if mask is not None:
        if int(mask.sum()) <= 4:
            return 0.0
        return float(lap[mask].var())
    return float(lap.var())


def find_asset(
    stem: str,
    directory: Path,
    exts: Sequence[str] = IMAGE_EXTS,
) -> Path | None:
    """Locate `<directory>/<stem><ext>` for the first matching non-empty extension."""
    for ext in exts:
        e = ext if ext.startswith(".") else f".{ext}"
        cand = directory / f"{stem}{e}"
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def safe_rel_url(target: Path, html_path: Path, base_url: str | None = None) -> str:
    """Return a clean POSIX URL relative to `html_path.parent` (never leaking home dirs)."""
    if base_url:
        b = base_url.rstrip("/")
        return f"{b}/{target.name}"
    rel = os.path.relpath(target.resolve(), start=html_path.resolve().parent)
    return Path(rel).as_posix()


def load_font(size: int, extra_paths: Iterable[str] = ()) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a crisp CJK-capable system font when available, falling back cleanly."""
    candidates = [
        *extra_paths,
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()
