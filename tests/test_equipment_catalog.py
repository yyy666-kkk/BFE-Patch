"""装备目录（gui/data/class_equipment.json）接入测试。

随发布包运行时执行（在包根目录）：
    gui/runtime/python.exe -B tests/test_equipment_catalog.py
"""
import re
import sys
import unittest
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gui import engine  # noqa: E402

ID = re.compile(r"[A-Za-z0-9_-]{1,63}")


def collect(catalog):
    weapons, gadgets = [], []
    classes = catalog.get("classes") or {}
    for cls in classes.values():
        for item in cls.get("primary") or []:
            weapons.append(item["id"])
        for item in cls.get("sidearms") or []:
            weapons.append(item["id"])
        for item in cls.get("gadgets") or []:
            gadgets.append(item["id"])
    shared = catalog.get("shared") or {}
    for item in shared.get("sidearms") or []:
        weapons.append(item["id"])
    for item in shared.get("grenades") or []:
        gadgets.append(item["id"])
    return weapons, gadgets


def main():
    catalog = engine.load_equipment_catalog()
    assert catalog, "catalog missing"
    assert set(catalog.get("classes") or {}) == {"assault", "medic", "support", "scout"}, catalog.get("classes")
    weapons, gadgets = collect(catalog)
    print("weapon ids: %d  gadget ids: %d" % (len(weapons), len(gadgets)))
    assert len(weapons) >= 120, len(weapons)
    assert len(gadgets) >= 30, len(gadgets)
    for item in weapons + gadgets:
        assert ID.fullmatch(item), item
    print("every catalog id is a legal resource identifier")

    # The console must accept catalog ids unchanged and write them through.
    picked_gadgets = ",".join(gadgets[:3])
    picked_weapons = ",".join(weapons[:3])
    result = engine.preview_config({"rules": {"banned_weapons": picked_weapons, "banned_gadgets": picked_gadgets}})
    assert result["valid"], result.get("errors")
    text = result["files"][engine.TWEAK_FILE]
    assert "banned_weapons=" + picked_weapons in text, text
    assert "banned_gadgets=" + picked_gadgets in text, text
    print("preview keeps catalog ids verbatim")

    # Out-of-catalog free text stays supported.
    assert engine.preview_config({"rules": {"banned_gadgets": "Mortar"}})["valid"]
    # Caps still apply.
    too_many = ",".join("G%d" % i for i in range(engine.MAX_BANNED_GADGETS + 1))
    assert not engine.preview_config({"rules": {"banned_gadgets": too_many}})["valid"]
    print("free text accepted, caps enforced")
    print("PASS equipment catalog wiring")


class EquipmentCatalogTests(unittest.TestCase):
    def test_catalog_and_config_round_trip(self):
        main()


if __name__ == "__main__":
    unittest.main()
