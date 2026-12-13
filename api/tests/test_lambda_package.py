"""The Lambda bundle copies api/*.py plus each package explicitly: a package missing from
scripts/build-lambda-package.sh would break every import of it in production (e.g. templates ->
fonts.catalog on every publish)."""

import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]
SCRIPT = API.parent / "scripts" / "build-lambda-package.sh"


def test_every_api_package_is_copied_into_the_lambda_bundle():
    packages = {p.parent.name for p in API.glob("*/__init__.py")} - {"tests"}
    script = SCRIPT.read_text()
    copied = set(re.findall(r'cp -R "\$ROOT/api/([a-z_]+)" "\$OUT/\1"', script))
    assert packages <= copied, f"add to build-lambda-package.sh: {sorted(packages - copied)}"
    for pkg in packages:
        assert f'"$OUT/{pkg}"' in script.split("find", 1)[1], f"{pkg}: add to the __pycache__ cleanup"
