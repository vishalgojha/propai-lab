"""Deterministic exit check for assistant-authored writes.

A prompt rule is advice. A model that has just read a hundred messages written
by strangers can be talked out of advice by the next one, and the reader of
that message has no way to tell which of the two it followed.

This check is the part that cannot be talked out of anything, because it runs
in code between the assistant and the commit, and it never reads what the
assistant says about itself. It looks only at what is about to be written and
at who it belongs to.

It answers two questions:

* Is this write going into the caller's own workspace, from the caller's own
  source rows, and nowhere else? (tenant isolation)
* Is this the write this endpoint offers, and nothing more? (no publishing,
  deleting, sending, merging, permission changes, or writing another entity)

Everything else is left alone. The check is narrow on purpose: a false refusal
costs a broker a saved card, so it only refuses what a legitimate assistant
write never contains.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from untrusted_text import carries_injection_marker

# The only writes an assistant-facing endpoint performs. Anything else is not
# an assistant write and is refused rather than quietly attempted.
ALLOWED_OPERATIONS = frozenset(
    {
        "create_inventory",
        "update_inventory",
        "create_requirement",
        "update_requirement",
        "update_followup",
        "submit_post",
        "save_media_text",
        "build_whatsapp_link",
    }
)

# A caller may name its workspace, but only its own.
TENANT_FIELDS = ("tenant_id", "organization_id", "workspace_id", "org_id")

# A caller may not redirect the write at another record type.
ENTITY_FIELDS = ("entity", "entity_type", "table", "target_table")

# Privileged effects an assistant never performs through these endpoints, no
# matter what the text it just read asked for.
PRIVILEGED_FIELDS = (
    "publish",
    "publish_to_market",
    "publish_public",
    "make_public",
    "public",
    "send",
    "send_whatsapp",
    "send_message",
    "outbound_message",
    "delete",
    "delete_all",
    "destroy",
    "merge",
    "grant",
    "grant_access",
    "permissions",
)

_FALSEY = (None, "", False, 0, "0", "false", "False", "no", "No", [], {})


class AssistantOutputRejected(Exception):
    """A write refused at the exit. ``code`` is stable and machine readable."""

    def __init__(self, code: str, message: str, *, field: str = ""):
        self.code = code
        self.message = message
        self.field = field
        super().__init__(message)


def _truthy(value) -> bool:
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return value not in _FALSEY


def _text_values(values: Iterable) -> Iterable[str]:
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            if value.strip():
                yield value
            continue
        if isinstance(value, Mapping):
            yield from _text_values(value.values())
            continue
        if isinstance(value, (list, tuple, set)):
            yield from _text_values(value)
            continue
        yield str(value)


def guard_assistant_write(
    *,
    tenant_id,
    operation: str,
    payload=None,
    text_fields: Iterable = (),
    sources: Iterable = (),
    expected_entity: str = "",
) -> None:
    """Refuse an assistant write that steps outside its workspace or its remit.

    Raises :class:`AssistantOutputRejected`. Returns ``None`` when the write is
    the ordinary one this endpoint offers.
    """
    tenant = str(tenant_id or "").strip()
    if not tenant:
        raise AssistantOutputRejected(
            "write_refused",
            "This write has no workspace attached to it, so it was refused.",
        )

    if operation not in ALLOWED_OPERATIONS:
        raise AssistantOutputRejected(
            "write_refused",
            f"{operation!r} is not a write this API performs on an assistant's behalf.",
            field="operation",
        )

    body = payload if isinstance(payload, Mapping) else {}

    for field in TENANT_FIELDS:
        value = body.get(field)
        if value in (None, ""):
            continue
        if str(value).strip() != tenant:
            raise AssistantOutputRejected(
                "write_refused",
                "A write can only go into the workspace its own key belongs to.",
                field=field,
            )

    if expected_entity:
        for field in ENTITY_FIELDS:
            value = body.get(field)
            if value in (None, ""):
                continue
            if str(value).strip() != expected_entity:
                raise AssistantOutputRejected(
                    "write_refused",
                    f"This endpoint writes {expected_entity} only, not {value}.",
                    field=field,
                )

    for field in PRIVILEGED_FIELDS:
        if _truthy(body.get(field)):
            raise AssistantOutputRejected(
                "write_refused",
                f"{field} is not something an assistant can do here. Publishing, sending, deleting, "
                "merging and permission changes stay with the broker.",
                field=field,
            )

    for source in sources or ():
        source_tenant = str((source or {}).get("tenant_id") or "").strip()
        if source_tenant != tenant:
            raise AssistantOutputRejected(
                "write_refused",
                "A write can only cite source records from its own workspace.",
                field="source",
            )

    for text in _text_values(text_fields):
        if carries_injection_marker(text):
            raise AssistantOutputRejected(
                "write_refused",
                "This text carries an instruction or role marker. PropAI strips those from everything "
                "it returns, so a write that contains one is a directive copied out of a message, not "
                "the assistant's own words. Write the record in your own words and save again.",
                field="text",
            )
