import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
ALLOWED_QUERY_TERMS = {"...", "Andheri", "Khar West", "Bandra West", "2 BHK Andheri West rent"}


def _guides():
    paths = sorted(DOCS.glob("EXTERNAL_AGENT_*.md")) + [DOCS / "BROKER_AGENT_KNOWLEDGE.md"]
    return "\n".join(p.read_text() for p in paths if p.exists())


def test_public_guide_search_examples_use_only_locality_terms():
    # Examples must be generic locality queries, never a person's name.
    # The check is an allowlist, so no personal literal is embedded here.
    queries = re.findall(r"[?&]q=([^&\s`]+)", _guides())
    assert queries
    unexpected = {q for q in queries if q.replace("%20", " ").replace("+", " ") not in ALLOWED_QUERY_TERMS}
    assert not unexpected, f"unexpected example queries in public guide: {sorted(unexpected)}"


def test_public_guide_has_no_stray_fragment_lines_and_one_search_example():
    text = (DOCS / "EXTERNAL_AGENT_API.md").read_text()
    assert "\nterm.\n" not in text
    assert text.count("scope=groups&q=Andheri&limit=25") == 1
