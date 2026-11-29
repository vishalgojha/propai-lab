from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def test_public_guides_use_generic_examples_only():
    text = "\n".join(p.read_text() for p in sorted(DOCS.glob("EXTERNAL_AGENT_*.md")) + [DOCS / "BROKER_AGENT_KNOWLEDGE.md"] if p.exists())
    assert "Testperson" not in text and "q=Andheri" in text


def test_public_guide_has_no_stray_fragment_lines_and_one_search_example():
    text = (DOCS / "EXTERNAL_AGENT_API.md").read_text()
    assert "\nterm.\n" not in text
    assert text.count("scope=groups&q=Andheri&limit=25") == 1
