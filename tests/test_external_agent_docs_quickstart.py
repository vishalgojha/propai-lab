from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs" / "EXTERNAL_AGENT_API.md"


def test_quickstart_covers_connection_steps_and_honesty():
    text = DOCS.read_text(encoding="utf-8")
    assert "## Quick start: connect an owner's workspace (assistants)" in text
    for phrase in (
        "Check you can do it",
        "POST /api/external/v1/connect/sessions",
        "Never invent `connect_url`",
        "returned only once",
        "GET /api/external/v1/health",
        "zero listings or messages proves only that the connection works",
        "never do either step for them",
        "A link to a chat is not a connection",
    ):
        assert phrase in text, phrase
    assert text.index("## Quick start") < text.index("## Endpoints")
