import re
import subprocess

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CRED_URL = re.compile(r"postgres(?:ql)?://[^\s:/@]+:(?!\$|<|\{|%s|\*|password|secret)[^\s@]{6,}@(?!localhost|127\.0\.0\.1|db\.active)")


def _tracked():
    out = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True)
    return [ROOT / p for p in out.splitlines()]


def test_no_database_credential_in_tracked_files():
    bad = []
    for path in _tracked():
        if path.suffix in {".png", ".jpg", ".ico", ".woff2", ".csv"} or not path.is_file():
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        if CRED_URL.search(text):
            bad.append(str(path.relative_to(ROOT)))
    assert not bad, f"credential-bearing connection string in: {bad}"


@pytest.mark.xfail(strict=True, reason="tracked CSV removal awaits owner approval; remove this marker with that change")
def test_generated_backfill_reports_are_not_tracked():
    tracked = [p.name for p in _tracked()]
    assert not any(name.endswith("_backfill_report.csv") for name in tracked)
    assert "local_reports/" in (ROOT / ".gitignore").read_text()
