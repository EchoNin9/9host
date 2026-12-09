#!/usr/bin/env python3
"""Write frontend/src/editor/feature-icons.json from api/templates/feature_icons.py (T-50).

The Python module is the single source of truth; the React side (the T-52 Features block mirror and
its icon picker) imports the JSON. api/tests/test_feature_icons.py fails when the
committed JSON differs from this export.

Usage:  python3 scripts/export_feature_icons.py [--check]
"""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "api" / "templates" / "feature_icons.py"
TARGET = ROOT / "frontend" / "src" / "editor" / "feature-icons.json"


def render() -> str:
    """The JSON text the frontend copy must contain (the module is import-free: load it by path)."""
    spec = importlib.util.spec_from_file_location("feature_icons", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return json.dumps(module.export(), indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the committed JSON is stale")
    args = parser.parse_args()
    text = render()
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != text:
            print(f"{TARGET.relative_to(ROOT)} is stale; run scripts/export_feature_icons.py", file=sys.stderr)
            return 1
        return 0
    TARGET.write_text(text, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
