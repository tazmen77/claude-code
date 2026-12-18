"""Project settings defaults and editable room classification rules (wet/dry split)."""
from __future__ import annotations

import copy
import re

# Keywords are matched as whole words against the upper-cased room name (Arabic as-is).
DEFAULT_RULES = {
    "wet": ["BATH", "BATHROOM", "TOILET", "WC", "W.C", "W.C.", "POWDER", "WASH", "WASHROOM", "LAUNDRY",
            "SHOWER", "ABLUTION", "WUDU", "LAV", "LAVATORY", "MAID BATH", "M.BATH", "BTH", "T&B", "TOILET & BATH",
            "حمام", "دورة مياه", "مغسلة", "غسيل", "وضوء", "تواليت"],
    "kitchen": ["KITCHEN", "KITCHENETTE", "PANTRY", "OUTDOOR KITCHEN", "DIRTY KITCHEN", "مطبخ"],
    "external": ["BALCONY", "TERRACE", "ROOF", "PARKING", "GARAGE", "CAR PORCH", "PORCH", "GARDEN", "YARD",
                 "POOL", "COURTYARD", "OUTDOOR", "BBQ", "SWIMMING", "LIFT", "ELEVATOR", "SHAFT", "DUCT", "VOID", "OPEN TO SKY", "بلكونة", "شرفة", "سطح", "موقف",
                 "حديقة", "فناء", "مسبح"],
    "dry": ["BEDROOM", "BED", "MASTER", "LIVING", "MAJLIS", "MAJLES", "DINING", "HALL", "LOBBY", "CORRIDOR",
            "PASSAGE", "STORE", "STORAGE", "DRESS", "DRESSING", "WARDROBE", "W.I.C", "WALK-IN", "MAID", "DRIVER",
            "GUARD", "OFFICE", "STUDY", "FAMILY", "GAMING", "GAME", "COFFEE", "LIFT LOBBY", "ENTRANCE", "ENTRY", "FOYER", "STAIR", "STAIRS", "GYM", "CINEMA",
            "PRAYER", "ELEC", "ELECTRICAL", "MECH", "PUMP", "SITTING", "RECEPTION", "GUEST", "LOUNGE", "PLAY",
            "LIBRARY", "ROOM", "BED ROOM", "غرفة", "نوم", "معيشة", "مجلس", "طعام", "صالة", "ممر", "مخزن", "خادمة",
            "سائق", "مكتب", "مدخل", "درج", "استقبال"],
}

DEFAULT_SETTINGS = {
    # heights (metres). None = unknown -> must be confirmed before a final estimate.
    "ceiling_height_m": None,
    "wet_wall_tile_height_m": None,       # None = full height (to ceiling)
    # RC5: bathrooms wet, laundry wet, kitchens dry by default (dry = tiled floor, painted walls); editable
    "kitchen_floor_as_wet": False,
    "kitchen_wall_finish": "paint",       # tile|paint|other
    "kitchen_wall_tile_height_m": None,   # None = full height
    "counter_tile_band_m": 0.60,          # 'tiles above counter' wall finishes: tiled band height (rest painted)
    "skirting_height_mm": 100,
    "waterproof_upturn_m": 0.30,
    "door_width_m": 0.90,
    "door_height_m": 2.10,
    "default_doors_per_room": 1,
    "include_external": False,
    "min_void_deduction_m2": 0.50,        # POMI convention: voids not exceeding 0.50 m2 are not deducted
    "dry_floor_finish": "porcelain",
    "dry_ceiling_finish": "gypsum",
    "include_mechanical": False,          # services review: electrical and plumbing on, mechanical opt-in
    "strict_validation": False,           # block BOQ exports until an independent reconciliation is signed off
    "rules": DEFAULT_RULES,
}


def merged_settings(stored: dict | None) -> dict:
    s = copy.deepcopy(DEFAULT_SETTINGS)
    for k, v in (stored or {}).items():
        if k == "rules" and isinstance(v, dict):
            s["rules"] = {cat: list(v.get(cat, DEFAULT_RULES[cat])) for cat in DEFAULT_RULES}
        else:
            s[k] = v
    return s


def _kw_regex(keyword: str) -> re.Pattern:
    kw = re.escape(keyword.upper().strip())
    # word-ish boundaries that also work for Arabic and dotted abbreviations
    return re.compile(rf"(?<![A-Z0-9؀-ۿ]){kw}(?![A-Z؀-ۿ])")


def classify(name: str, rules: dict) -> tuple[str, str | None]:
    """Return (category, matched keyword).

    Keywords that are part of a longer matched keyword drop out ('LIFT' in 'LIFT LOBBY', 'OUTDOOR' in
    'OUTDOOR KITCHEN', 'MAID' in 'MAID BATH'); among the rest wet > kitchen > external > dry, so
    'OUTDOOR T&B' and 'MAID'S T&B' are wet. Unmatched -> dry."""
    n = " ".join(name.upper().split())
    if not n:
        return "dry", None
    hits = []
    for rank, cat in enumerate(("wet", "kitchen", "external", "dry")):
        for kw in rules.get(cat, []):
            k = kw.upper().strip()
            if k and _kw_regex(k).search(n):
                hits.append((rank, cat, k))
    hits = [h for h in hits if not any(h[2] != o[2] and h[2] in o[2] for o in hits)]
    if not hits:
        return "dry", None
    rank, cat, kw = min(hits, key=lambda h: (h[0], -len(h[2])))
    return cat, kw


def all_room_keywords(rules: dict) -> list[str]:
    out = []
    for cat in ("wet", "kitchen", "external", "dry"):
        out.extend(rules.get(cat, []))
    return sorted({k.upper() for k in out if len(k.strip()) >= 2}, key=len, reverse=True)
