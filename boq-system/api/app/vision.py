"""Claude vision fallback for scanned drawings / outlined text: reads room labels and their positions."""
from __future__ import annotations

import base64
import io
import json
import math
import os

from PIL import Image

MODEL = os.environ.get("BOQ_VISION_MODEL", "claude-opus-5-5")
MAX_EDGE, MAX_TOKENS_VIS = 2576, 4784  # high-resolution image tier (Claude 4.7+)

SCHEMA = {
    "type": "object",
    "properties": {
        "rooms": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "size_text": {"type": "string"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["name", "size_text", "x", "y"],
                "additionalProperties": False,
            },
        },
        "scale_text": {"type": "string"},
        "level": {"type": "string"},
        "is_floor_plan": {"type": "boolean"},
    },
    "required": ["rooms", "scale_text", "level", "is_floor_plan"],
    "additionalProperties": False,
}

PROMPT = """This image is (part of) an architectural construction drawing.
List every ROOM NAME LABEL written inside a room on the floor plan (e.g. "BEDROOM", "BATH", "KITCHEN",
"MAJLIS", Arabic names such as "حمام"). For each label give:
- name: the room name exactly as written (keep numbering such as "BEDROOM 2")
- size_text: the room size written with the label if any (e.g. "1800x2000", "3.60x4.20"), else ""
- x, y: absolute pixel coordinates in THIS image of the centre of the label text
Ignore title blocks, legends, notes, door/window tags, dimension strings and grid bubbles.
Also return scale_text (e.g. "1:100" if printed, else ""), level (e.g. "Ground Floor" if the plan title says, else "")
and is_floor_plan (false for elevations, sections, details or schedules)."""


def api_key(stored: str | None) -> str | None:
    return os.environ.get("ANTHROPIC_API_KEY") or stored or None


def _resized_size(width: int, height: int) -> tuple[int, int]:
    def fits(w, h):
        return (math.ceil(w / 28) * 28 <= MAX_EDGE and math.ceil(h / 28) * 28 <= MAX_EDGE
                and math.ceil(w / 28) * math.ceil(h / 28) <= MAX_TOKENS_VIS)
    if fits(width, height):
        return width, height
    if height > width:
        h, w = _resized_size(height, width)
        return w, h
    aspect = width / height
    lo, hi = 1, width
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)


def _tiles(w: int, h: int) -> list[tuple[int, int, int, int]]:
    """Split large sheets so labels stay legible after the API's resize. 10% overlap."""
    nx = 1 if w <= 3000 else 2 if w <= 6500 else 3
    ny = 1 if h <= 3000 else 2 if h <= 6500 else 3
    tw, th = w / nx, h / ny
    ox, oy = tw * 0.1, th * 0.1
    out = []
    for i in range(nx):
        for j in range(ny):
            x0, y0 = max(int(i * tw - ox), 0), max(int(j * th - oy), 0)
            x1, y1 = min(int((i + 1) * tw + ox), w), min(int((j + 1) * th + oy), h)
            out.append((x0, y0, x1, y1))
    return out


def read_labels(img_path: str, key: str) -> dict:
    """Returns {"rooms":[{name,size_text,x,y}] in full-image pixels, "scale_text", "level", "is_floor_plan"}."""
    import anthropic  # imported lazily so the API runs without the SDK configured

    client = anthropic.Anthropic(api_key=key)
    im = Image.open(img_path).convert("RGB")
    W, H = im.size
    merged = {"rooms": [], "scale_text": "", "level": "", "is_floor_plan": False}
    for (x0, y0, x1, y1) in _tiles(W, H):
        tile = im.crop((x0, y0, x1, y1))
        rw, rh = _resized_size(tile.width, tile.height)
        if (rw, rh) != tile.size:
            tile = tile.resize((rw, rh), Image.LANCZOS)
        buf = io.BytesIO()
        tile.save(buf, format="PNG")
        data = base64.standard_b64encode(buf.getvalue()).decode()
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
                {"type": "text", "text": PROMPT},
            ]}],
        )
        if resp.stop_reason == "refusal":
            continue
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            out = json.loads(text)
        except json.JSONDecodeError:
            continue
        sx, sy = (x1 - x0) / rw, (y1 - y0) / rh
        for r in out.get("rooms", []):
            px = x0 + min(max(r["x"], 0), rw) * sx
            py = y0 + min(max(r["y"], 0), rh) * sy
            if any(abs(px - q["x"]) < 40 and abs(py - q["y"]) < 40 and q["name"] == r["name"]
                   for q in merged["rooms"]):
                continue  # duplicate from tile overlap
            merged["rooms"].append({"name": r["name"], "size_text": r["size_text"], "x": px, "y": py})
        merged["scale_text"] = merged["scale_text"] or out.get("scale_text", "")
        merged["level"] = merged["level"] or out.get("level", "")
        merged["is_floor_plan"] = merged["is_floor_plan"] or bool(out.get("is_floor_plan"))
    return merged
