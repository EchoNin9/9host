#!/usr/bin/env python3
"""Write the frontend copy of the font catalogue (ADR-0004 §2.1).

    python3 scripts/export_font_catalog.py            # writes frontend/src/editor/font-catalog.json
    python3 scripts/export_font_catalog.py --stdout   # prints it (used by the pytest drift check)

The Python catalogue (api/fonts/catalog.py) is the source of truth. Re-run this after any
catalogue change; api/tests/test_fonts.py fails while the committed JSON is stale.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "api"))

from fonts.catalog import catalog_json  # noqa: E402

OUT = os.path.join(ROOT, "frontend", "src", "editor", "font-catalog.json")


def render() -> str:
    return json.dumps(catalog_json(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--stdout" in argv:
        sys.stdout.write(text)
        return 0
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"Wrote {os.path.relpath(OUT, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
