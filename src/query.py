"""CLI:  python -m src.query [-r] <question>      (-r = retrieval only, no LLM call)"""
import os
import sys

from src.context import reorder_for_context
from src.pipeline import Pipeline

GEN_MODEL = "gpt-5.6-luna"

PROMPT = """Du er en assistent, der svarer på spørgsmål om et dansk udbudsmateriale.

Hvis konteksten kun henviser til et andet dokument, som ikke indgår i konteksten,
så oplys dette og gengiv ikke andet indhold som svar på spørgsmålet

Angiv altid kilde i formatet (dokumentnavn, side N) efter hver påstand.

KONTEKST:
{context}

SPØRGSMÅL: {question}

SVAR:"""


def make_llm():
    from dotenv import load_dotenv      # imported here: retrieval-only use needs no OpenAI
    from openai import OpenAI
    load_dotenv()
    return OpenAI(api_key=os.environ["OPENAI_API_KEY"])


def location(r):
    loc = f"{r['source']}, side {r['page']}"
    if r.get("section"):
        loc += f", {r['section']}"
    if r.get("delaftale"):
        loc += f", delaftale {r['delaftale']}"
    return loc


def build_context(results):
    """results best-first; strongest chunks placed at the edges of the prompt (W3 §10)."""
    return "\n\n".join(f"[{location(r)}]\n{r['text']}"
                       for r in reorder_for_context(results))


def generate(question, results, llm):
    prompt = PROMPT.format(context=build_context(results), question=question)
    resp = llm.chat.completions.create(
        model=GEN_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.choices[0].message.content


def stream_generate(question, results, llm):
    """Yield the answer in pieces as the model produces them."""
    prompt = PROMPT.format(context=build_context(results), question=question)
    stream = llm.chat.completions.create(
        model=GEN_MODEL,
        messages=[{"role": "user", "content": prompt}],
        stream=True,
    )
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


def answer(question, pipeline, llm, k=5):
    results = pipeline.retrieve(question, k=k)
    return generate(question, results, llm), results


def main(argv):
    retrieve_only = "-r" in argv
    question = " ".join(a for a in argv if a != "-r")
    if not question:
        sys.exit('usage: python -m src.query [-r] "spørgsmål"')

    pipeline = Pipeline()
    if retrieve_only:
        for i, r in enumerate(pipeline.retrieve(question), start=1):
            print(f"\n[{i}] {location(r)} ({r['score']:.3f})")
            print(r["text"][:200].replace("\n", " "))
        return

    text, results = answer(question, pipeline, make_llm())
    print(f"\n{text}\n\n--- kilder ---")
    for i, r in enumerate(results, start=1):
        print(f"[{i}] {location(r)} ({r['score']:.3f})")


if __name__ == "__main__":
    main(sys.argv[1:])
