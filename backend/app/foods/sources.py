"""Parsers for the two food databases: USDA FoodData Central (JSON) and the
Vietnamese food composition table 2007 (PDF).

Shared by the labeling helper (`scripts/lookup.py`) and the ETL (`app.foods.etl`),
so both read the databases the same way. Standard library only, so
`scripts/lookup.py` can import it without the backend's dependencies.

Every parser returns plain dicts:
    {"fdc_id", "source", "name", "per_100g": {calories, protein, carb, fat}, "portions",
     and for the VN table also "name_en", "waste_pct"}
"""

import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

SOURCE_BY_DATATYPE = {
    "SR Legacy": "usda_sr_legacy",
    "Foundation": "usda_foundation",
    "Survey (FNDDS)": "usda_fndds",
}

# USDA nutrient numbers. Energy: 208 is "Energy (kcal)"; many Foundation foods
# only report the Atwater variants, so fall back to Specific (958), then General (957).
# Never use 268, which is Energy in kJ.
ENERGY_NUMBERS = ["208", "958", "957"]
MACRO_NUMBERS = {"protein": "203", "carb": "205", "fat": "204"}


# --- Vietnamese food composition table (PDF) --------------------------------

# Food names in the PDF use the legacy TCVN3 (ABC) font encoding, e.g.
# "Ng« b¾p t−¬i" = "Ngô bắp tươi". Map those glyphs back to Unicode.
_TCVN3 = dict(
    zip(
        "¸µ¶·¹¨¾»¼½Æ©ÊÇÈÉËÐÌÎÏÑªÕÒÓÔÖÝ×ØÜÞãßáâä«èåæçé¬íêëìîóïñòô­øõö÷ùýúûüþ®¡¢£¤¥¦§",
        "áàảãạăắằẳẵặâấầẩẫậéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵđĂÂÊÔƠƯĐ",
    )
)
_TCVN3.update({"−": "ư", "μ": "à"})  # how pdftotext renders the ư / à glyphs

_NUM = r"([\d.]+|-)"
_VN_PATTERNS = {
    "calories": rf"Năng lượng \(Energy ?\)\s+KCal\s+{_NUM}",
    "protein": rf"^\s*Protein\s+g\s+{_NUM}",
    "carb": rf"Glucid \(Carbohydrate\)\s+g\s+{_NUM}",
    "fat": rf"Lipid \(Fat\)\s+g\s+{_NUM}",
}


def _from_tcvn3(text: str) -> str:
    return "".join(_TCVN3.get(c, c) for c in text)


def parse_vn_pdf(path: Path, strict: bool = False) -> list[dict]:
    """Parse the Vietnamese table. Needs `pdftotext` (poppler).

    strict=False (labeling): warn and return [] when pdftotext is missing.
    strict=True (ETL): raise, so a load never silently drops every VN food.
    """
    if shutil.which("pdftotext") is None:
        if strict:
            raise RuntimeError(
                "pdftotext not installed (poppler): cannot read the Vietnamese table"
            )
        print(
            "warning: pdftotext not installed (poppler), skipping the Vietnamese table",
            file=sys.stderr,
        )
        return []
    text = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    foods = []
    # One food per page; each page starts with "Tên thực phẩm (Vietnamese):" (TCVN3-encoded).
    for block in re.split(r"(?=T\S*n th\S*c ph\S*m \(Vietnamese\):)", text)[1:]:
        vn = re.search(r"\(Vietnamese\):\s+(.+?)\s{2,}STT:", block)
        en = re.search(r"\(English\):\s+(.+?)\s{2,}M\S* s\S*:\s*(\d+)", block)
        waste = re.search(r"\(%\):\s*([\d.]+)", block)
        if not (vn and en):
            continue
        per_100g = {}
        for name, pattern in _VN_PATTERNS.items():
            m = re.search(pattern, block, re.MULTILINE)
            per_100g[name] = float(m.group(1)) if m and m.group(1) != "-" else None
        name_en = en.group(1).strip(" -")
        foods.append(
            {
                "fdc_id": en.group(2),  # "Mã số" in the table
                "source": "vn_fct",
                "name": _from_tcvn3(vn.group(1).strip()),
                "name_en": name_en,
                "waste_pct": float(waste.group(1)) if waste else None,
                "per_100g": per_100g,
                "portions": [],
            }
        )
    return foods


def fold(text: str) -> str:
    """Lowercase and strip Vietnamese accents, so "thit lon" matches "Thịt lợn"."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


def doc_text(food: dict) -> str:
    """What retrieval sees for a food (BM25 and embeddings alike): the name, plus the
    English name the VN table carries. One function, so both retrievers index the same text."""
    return " ".join(filter(None, [food["name"], food.get("name_en")]))


# --- USDA FoodData Central (JSON) -------------------------------------------


def extract(food: dict) -> dict:
    """One FDC food record -> our dict (per 100 g values, household portions)."""
    by_number = {
        n["nutrient"].get("number"): n.get("amount")
        for n in food.get("foodNutrients", [])
        if n.get("amount") is not None
    }
    calories = next((by_number[k] for k in ENERGY_NUMBERS if k in by_number), None)
    portions = []
    for p in food.get("foodPortions", []):
        if not p.get("gramWeight"):  # FNDDS "Quantity not specified" rows have 0 g
            continue
        if p.get(
            "portionDescription"
        ):  # FNDDS: "1 cup", "1 bowl"; its modifier is a code
            portions.append(
                {"portion": p["portionDescription"], "grams": p["gramWeight"]}
            )
            continue
        unit = p.get("measureUnit", {}).get("name", "")
        unit = "" if unit == "undetermined" else unit
        label = " ".join(
            str(x)
            for x in (
                p.get("amount") or p.get("value", ""),
                unit,
                p.get("modifier", ""),
            )
            if x
        )
        portions.append({"portion": label.strip(), "grams": p.get("gramWeight")})
    return {
        "fdc_id": str(food["fdcId"]),
        "source": SOURCE_BY_DATATYPE.get(food.get("dataType"), food.get("dataType")),
        "name": food["description"],
        "per_100g": {
            "calories": calories,
            **{name: by_number.get(num) for name, num in MACRO_NUMBERS.items()},
        },
        "portions": portions,
    }
