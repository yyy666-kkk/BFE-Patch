"""Regenerate the native weapon-family table from the GUI catalog."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def render(catalog):
    items = list(catalog["shared"]["sidearms"])
    for cls in catalog["classes"].values():
        items.extend(cls["primary"] + cls["sidearms"])
    families = {}
    for item in items:
        family = item["id"].removeprefix("U_").split("_", 1)[0]
        side = item["faction"].upper()
        if not family.isascii() or not family.isalnum() or side not in ("ENTENTE", "CENTRAL", "SHARED"):
            raise ValueError(item["id"])
        if families.setdefault(family, side) != side:
            raise ValueError(f"Variants disagree on faction: {family}")
    return ("/* Compact export of gui/data/class_equipment.json: one row per asset family. */\n"
            + "".join(f'{{"{family}", {families[family]}}},\n' for family in sorted(families, key=str.lower)))


if __name__ == "__main__":
    catalog = json.loads((ROOT/"gui/data/class_equipment.json").read_text(encoding="utf-8-sig"))
    (ROOT/"proxy/faction_families.inc").write_text(render(catalog), encoding="ascii", newline="\n")
