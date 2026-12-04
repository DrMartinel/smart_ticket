"""
The SQL each query sends. Session fakes return canned rows, so without these a
dropped filter would only show up as wrong rows in production. Assertions
target each query's purpose, not the full SQL text.
"""

from __future__ import annotations


from ai_engine.core.config import settings
from ai_engine.graph.nodes.retrieve.bm25 import bm25_search
from ai_engine.graph.nodes.retrieve.vector import vector_search
from ai_engine.graph.nodes.fewshot import select_fewshots
from ai_engine.graph.nodes.infer.proposals import PROPOSED_INTENTS


def _only_statement(db) -> tuple[str, dict]:
    [session] = db.sessions
    [(sql, params)] = session.executed
    return " ".join(sql.split()), params


def test_vector_search_orders_by_cosine_distance_over_embedded_chunks_only(fake_db, use_db):
    """ORDER BY must be the bare `<=>` expression the HNSW index can serve.
    Ordering by the derived similarity still returns correct rows, via a
    full scan — a silent latency regression.
    """

    db = use_db(fake_db())
    vector_search([0.1, 0.2])
    sql, params = _only_statement(db)

    assert "kb_chunks.embedding IS NOT NULL" in sql
    assert "kb_articles.is_active IS true" in sql
    assert "ORDER BY kb_chunks.embedding <=> %(embedding_1)s" in sql
    assert "JOIN kb_articles ON kb_articles.id = kb_chunks.article_id" in sql
    assert params["embedding_1"] == [0.1, 0.2]
    assert settings.vector_top_k in params.values()


def test_bm25_search_uses_match_disjunction_and_ranks_by_bm25_score(fake_db, use_db):
    """`|||` lets a chunk match on SOME of the ticket's words. The old
    `plainto_tsquery` required all of them in one chunk and matched nothing
    on the English golden set, silently (ADR-0013). `pdb.score` is real BM25,
    with the IDF that `ts_rank_cd` lacked.
    """

    db = use_db(fake_db())
    bm25_search("ERR-4042 on login")
    sql, params = _only_statement(db)

    assert "kb_chunks.content ||| %(content_1)s" in sql
    assert "kb_chunks.section_title ||| %(section_title_1)s" in sql
    assert "pdb.score(kb_chunks.id) AS score" in sql
    assert "kb_articles.is_active IS true" in sql
    assert "ORDER BY score DESC" in sql
    assert "plainto_tsquery" not in sql
    assert "ts_rank" not in sql
    assert params["content_1"] == params["section_title_1"] == "ERR-4042 on login"
    assert settings.bm25_top_k in params.values()


def test_fewshot_selection_excludes_retracted_and_expired_examples(fake_db, make_state, use_db):
    """A retracted example (its source ticket reopened) has a suspect label;
    showing it to the model teaches the mistake. Nothing else would notice
    these filters going missing.
    """

    db = fake_db()
    use_db(db)
    select_fewshots(make_state(query_embedding=[0.3]))
    sql, params = _only_statement(db)

    assert "fewshot_examples.retracted_at IS NULL" in sql
    assert "fewshot_examples.expires_at > now()" in sql
    assert "fewshot_examples.embedding IS NOT NULL" in sql
    assert "ORDER BY fewshot_examples.embedding <=>" in sql
    assert settings.fewshot_k in params.values()


def test_fewshot_selection_skips_examples_of_an_old_proposal_shape(fake_db, make_state, use_db):
    """An example saved as `route_to_team` with `self_confidence` would teach the old shape."""
    db = fake_db()
    use_db(db)
    select_fewshots(make_state(query_embedding=[0.3]))
    sql, params = _only_statement(db)

    assert "(fewshot_examples.output_json ->> %(output_json_1)s) IN (" in sql
    assert params["output_json_1"] == "proposed_intent"
    assert params["param_1"] == list(PROPOSED_INTENTS)
