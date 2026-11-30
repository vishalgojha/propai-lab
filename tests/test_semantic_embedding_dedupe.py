"""Dedupe-before-embed planning: identical raw message texts must embed once
and link every duplicate source to the shared vector."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from semantic_embeddings import dedupe_plan

TENANT = "b841327d-081c-4632-932e-8fba73b2061a"


def _item(source_id, digest, entity_type="raw_message", tenant=TENANT):
    job = {
        "id": source_id * 10,
        "entity_type": entity_type,
        "tenant_id": tenant,
        "source_table": "raw_messages",
        "source_id": source_id,
    }
    return (job, {"id": source_id}, "text-" + digest, {}, digest)


def test_existing_vector_links_without_embedding():
    items = [_item(1, "aaa"), _item(2, "bbb")]
    to_embed, links_now, links_after = dedupe_plan(items, {(TENANT, "aaa"): 42})
    assert [i[0]["source_id"] for i in to_embed] == [2]
    assert links_now == [(items[0][0], 42)]
    assert links_after == []


def test_within_batch_duplicates_defer_linking_to_new_vector():
    items = [_item(1, "aaa"), _item(2, "aaa"), _item(3, "aaa")]
    to_embed, links_now, links_after = dedupe_plan(items, {})
    assert [i[0]["source_id"] for i in to_embed] == [1]
    assert links_now == []
    assert [j["source_id"] for j, key in links_after] == [2, 3]
    assert all(key == (TENANT, "aaa") for _j, key in links_after)


def test_mixed_new_existing_and_batch_duplicates():
    items = [_item(1, "aaa"), _item(2, "bbb"), _item(3, "aaa"), _item(4, "bbb")]
    to_embed, links_now, links_after = dedupe_plan(items, {(TENANT, "bbb"): 7})
    assert [i[0]["source_id"] for i in to_embed] == [1]
    # both copies of "bbb" link to the existing vector, no provider call
    assert links_now == [(items[1][0], 7), (items[3][0], 7)]
    assert [j["source_id"] for j, _k in links_after] == [3]


def test_dedupe_scopes_per_tenant():
    other = _item(2, "aaa", tenant="00000000-0000-0000-0000-000000000000")
    items = [_item(1, "aaa"), other]
    to_embed, links_now, links_after = dedupe_plan(items, {(TENANT, "aaa"): 42})
    assert [i[0]["source_id"] for i in to_embed] == [2]
    assert links_now == [(items[0][0], 42)]
    assert links_after == []


def test_non_raw_message_and_null_tenant_never_dedupe():
    listing = _item(5, "aaa", entity_type="listing")
    null_tenant = _item(6, "aaa", tenant=None)
    items = [_item(1, "aaa"), listing, null_tenant]
    to_embed, links_now, links_after = dedupe_plan(items, {(TENANT, "aaa"): 42})
    assert [i[0]["source_id"] for i in to_embed] == [5, 6]
    assert links_now == [(items[0][0], 42)]
    assert links_after == []
