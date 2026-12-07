from src.rerank import rerank_with_fallback


class Works:
    def rerank(self, query, chunks, candidates, **kw):
        return [(candidates[0], 1.0)]


class Fails:
    def rerank(self, *a, **kw):
        raise ConnectionError("Cohere unreachable")


def test_primary_used_when_it_works():
    ranked, used = rerank_with_fallback(Works(), lambda: 1 / 0, "q", [], [7])
    assert ranked == [(7, 1.0)] and used == "Works"          # fallback never created


def test_fallback_used_when_primary_fails():
    ranked, used = rerank_with_fallback(Fails(), Works, "q", [], [7])
    assert ranked == [(7, 1.0)] and used == "Works (fallback)"
