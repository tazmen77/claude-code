"""Project settings defaults and editable room classification rules (wet/dry split)."""
from __future__ import annotations

import copy
import re

# Keywords are matched as whole words against the upper-cased room name (Arabic as-is).
DEFAULT_RULES = {
    "wet": ["BATH", "BATHROOM", "TOILET", "WC", "W.C", "W.C.", "POWDER", "WASH", "WASHROOM", "LAUNDRY",
            "SHOWER", "ABLUTION", "WUDU", "LAV", "LAVATORY", "MAID BATH", "M.BATH", "BTH",
            "حمام", "دورة مياه", "مغسلة", "غسيل", "وضوء", "تواليت"],
    "kitchen": ["KITCHEN", "KITCHENETTE", "PANTRY", "OUTDOOR KITCHEN", "DIRTY KITCHEN", "مطبخ"],
    "external": ["BALCONY", "TERRACE", "ROOF", "PARKING", "GARAGE", "CAR PORCH", "PORCH", "GARDEN", "YARD",
                 "POOL", "COURTYARD", "SHAFT", "DUCT", "VOID", "OPEN TO SKY", "بلكونة", "شرفة", "سطح", "موقف",
                 "حديقة", "فناء", "مسبح"],
    "dry": ["BEDROOM", "BED", "MASTER", "LIVING", "MAJLIS", "MAJLES", "DINING", "HALL", "LOBBY", "CORRIDOR",
            "PASSAGE", "STORE", "STORAGE", "DRESS", "DRESSING", "WARDROBE", "W.I.C", "WALK-IN", "MAID", "DRIVER",
            "GUARD", "OFFICE", "STUDY", "FAMILY", "ENTRANCE", "ENTRY", "FOYER", "STAIR", "STAIRS", "GYM", "CINEMA",
            "PRAYER", "ELEC", "ELECTRICAL", "MECH", "PUMP", "SITTING", "RECEPTION", "GUEST", "LOUNGE", "PLAY",
            "LIBRARY", "ROOM", "BED ROOM", "غرفة", "نوم", "معيشة", "مجلس", "طعام", "صالة", "ممر", "مخزن", "خادمة",
            "سائق", "مكتب", "مدخل", "درج", "استقبال"],
}

DEFAULT_SETTINGS = {
    # heights (metres). None = unknown -> must be confirmed before a final estimate.
    "ceiling_height_m": None,
    "wet_wall_tile_height_m": None,       # None = full height (to ceiling)
    "kitchen_floor_as_wet": True,
    "kitchen_wall_finish": "tile",        # tile|paint|other
    "kitchen_wall_tile_height_m": None,   # None = full height
    "skirting_height_mm": 100,
    "waterproof_upturn_m": 0.30,
    "door_width_m": 0.90,
    "door_height_m": 2.10,
    "default_doors_per_room": 1,
    "include_external": False,
    "min_void_deduction_m2": 0.50,        # POMI convention: voids not exceeding 0.50 m2 are not deducted
    "dry_floor_finish": "porcelain",
    "dry_ceiling_finish": "gypsum",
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
    """Return (category, matched keyword). Order: wet > kitchen > external > dry. Unmatched -> dry."""
    n = " ".join(name.upper().split())
    if not n:
        return "dry", None
    for cat in ("wet", "kitchen", "external", "dry"):
        # longest keywords first so "MAID BATH" wins over "MAID"
        for kw in sorted(rules.get(cat, []), key=len, reverse=True):
            if kw and _kw_regex(kw).search(n):
                return cat, kw
    return "dry", None


def all_room_keywords(rules: dict) -> list[str]:
    out = []
    for cat in ("wet", "kitchen", "external", "dry"):
        out.extend(rules.get(cat, []))
    return sorted({k.upper() for k in out if len(k.strip()) >= 2}, key=len, reverse=True)
