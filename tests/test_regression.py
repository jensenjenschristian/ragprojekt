import pytest
from src.eval_specs import SPECS, QUESTIONS, SPECS_W3, QUESTIONS_W3
from src.evaluate import rank_of

# W3 §9, hosted rerank-v5.0-pro
EXPECTED = {"Q1": 1, "Q2": 2, "Q5": 1, "Q6": 2, "Q7": 1, "Q8": 1, "Q9": 2, "Q10": 1,
            "Q11": 1, "Q12": 1, "Q13": 3, "Q14": 1, "Q15": 1, "Q16": 1, "Q17": 1}
NOISE = {"Q6", "Q12", "Q13"}   # declared noise / multi-answer spec (W3 §1, §3)

QS = {**QUESTIONS, **QUESTIONS_W3}
SP = {**SPECS, **SPECS_W3}


@pytest.fixture(scope="module")
def pipeline():
    from src.pipeline import Pipeline
    return Pipeline(include_uploads=False)   # frozen corpus only: uploads can't move the baseline


@pytest.mark.slow
@pytest.mark.parametrize("qid", list(EXPECTED))
def test_rank(pipeline, qid):
    results = pipeline.retrieve(QS[qid])
    assert results[0]["reranker"] == "CohereReranker"   # a fallback would test a different system
    rank = rank_of(results, SP[qid])
    if qid in NOISE:
        assert rank is not None          # must be found; exact rank is a tie-break
    else:
        assert rank == EXPECTED[qid]
