import math

from eval.ragops.metrics import add_typos, cosine, ndcg_at_k, percentile, recall_at_k, reciprocal_rank

REL = [{"doc": "a.pdf", "page": 3}, {"doc": "b.pdf", "page": 1}]


def chunk(doc, page):
    return {"doc_id": doc, "page": page}


def test_recall_mrr_ndcg_known_values():
    retrieved = [chunk("x.pdf", 1), chunk("a.pdf", 3), chunk("c.pdf", 2), chunk("b.pdf", 1)]
    assert recall_at_k(REL, retrieved, 3) == 0.5
    assert recall_at_k(REL, retrieved, 5) == 1.0
    assert reciprocal_rank(REL, retrieved) == 0.5
    expected = (1 / math.log2(3) + 1 / math.log2(5)) / (1 + 1 / math.log2(3))
    assert abs(ndcg_at_k(REL, retrieved, 5) - expected) < 1e-9


def test_wrong_page_is_not_a_hit_and_no_hit_is_zero():
    assert recall_at_k([{"doc": "a.pdf", "page": 3}], [chunk("a.pdf", 4)], 5) == 0.0
    assert reciprocal_rank(REL, [chunk("z.pdf", 1)]) == 0.0
    assert ndcg_at_k(REL, [], 5) == 0.0


def test_percentile_cosine_typos():
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10 and percentile([1, 2, 3, 4], 0.5) == 2
    assert abs(cosine([1, 0], [1, 0]) - 1) < 1e-9 and cosine([1, 0], [0, 1]) == 0
    q = "What happens if a student remains on academic warning"
    assert add_typos(q, 1) == add_typos(q, 1) and add_typos(q, 1) != q
