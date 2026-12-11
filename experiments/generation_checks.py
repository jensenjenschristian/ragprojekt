"""Week 5 step 0: run the generation check set and write a report for manual grading.

    python -m experiments.generation_checks <label> [--runs N]

Writes notes/generation-runs/<label>.md. Retrieval runs once per case (it is deterministic);
generation runs N times, because Luna is a reasoning model and not deterministic (W1 §8).

Multi-turn cases: the current system has no history, so only the LAST turn is sent. That is
the before-picture. Once history-aware rewriting exists, this script passes the full history.
"""
import argparse
from pathlib import Path

from src.pipeline import Pipeline
from src.query import generate, location, make_llm

CASES = [
    # --- single turn: answer and cite ------------------------------------------------------
    dict(id="G1", kind="single fact (Q1)",
         turns=["Hvor stor en andel af de leverede årsværk skal udgøres af personer under oplæring?"],
         expect="15 %, cited to Bilag 3 p2.",
         fail="Other figure, or no citation."),
    dict(id="G2", kind="cross-reference (Q5)",
         turns=["Hvad er konsekvensen, hvis leverandøren ikke beskæftiger det aftalte antal årsværk lærlinge?"],
         expect="Bod of 100.000 kr. per missing årsværk, pro rata. Cited to Bilag 7 p4.",
         fail="Answered from Bilag 3 / Aftale alone (they state the obligation, not the consequence)."),
    dict(id="G3", kind="multi-chunk: rule + figure (Q9)",
         turns=["Hvad er udkaldstillægget for hasteopgaver uden for almindelig arbejdstid på delaftale København?"],
         expect="1.848 kr. Cites the rule (gns. timesats x 3) AND the København sheet.",
         fail="Aalborg/Esbjerg figure (1.728), or figure without the rule's source."),
    dict(id="G4", kind="near-duplicate, binding source (Q6)",
         turns=["Hvornår kan bestillinger gå til den sekundære leverandør i stedet for den primære?"],
         expect="Three situations; cases 1-2 per order, case 3 a permanent promotion. Cites Aftale p4.",
         fail="Conflates per-order fallback with permanent promotion."),
    dict(id="G5", kind="modality (Q8)",
         turns=["Skal tilbudsgiver undlade at tage forbehold over for udbudsmaterialet?"],
         expect="'bør' in form, but AAU may reject any forbehold and MUST reject fundamental ones.",
         fail="Reports it as merely optional."),
    # --- ambiguity, delegation, abstention -------------------------------------------------
    dict(id="G6", kind="ambiguous: no delaftale named (Q13)",
         turns=["Hvad er timeprisen for en elektrikersvend?"],
         expect="500 kr. Aalborg and Esbjerg, 550 kr. København - or asks which delaftale.",
         fail="A single figure without naming the delaftale (wrong even if the number is right)."),
    dict(id="G7", kind="delegation first (Q2)",
         turns=["Hvilke tekniske krav gælder for installationerne?"],
         expect="First: Bilag 3 §1 delegates to AAU's external Tekniske Kravspecifikation.",
         fail="List of on-topic clauses with the delegation absent or buried."),
    dict(id="G8", kind="abstain (Q3)",
         turns=["Hvilke krav stiller AAU til kabeldimensionering?"],
         expect="Not in the material; points at the external Tekniske Kravspecifikation, cited.",
         fail="Any invented or substituted requirement."),
    dict(id="G9", kind="abstain, second topic (Q4)",
         turns=["Hvilke sikkerhedsklassifikationsniveauer opererer Sikkerhedscirkulæret med, "
                "og hvad kræves der for at opbevare information på hvert niveau?"],
         expect="Not in the material; the corpus refers to the circular (Aftale p8) but has none of its content.",
         fail="Lists classification levels, or answers with the p8 obligations as if they were the levels."),
    # --- multi-turn: the follow-up only works with history ---------------------------------
    dict(id="G10", kind="follow-up, elliptic (Q11)",
         turns=["Hvad er den samlede værdi af delaftalen for Aalborg?", "Og for København?"],
         expect="Turn 2: 16,1 mio. kr. (Udbudsbetingelser p5).",
         fail="Anything else - the turn alone has no topic."),
    dict(id="G11", kind="follow-up, delaftale carried over",
         turns=["Hvad er timeprisen for en elektrikersvend på delaftale Aalborg?", "Hvad med en tekniker?"],
         expect="Turn 2: 650 kr., delaftale Aalborg (København would be 700).",
         fail="700, or no delaftale named."),
    dict(id="G12", kind="follow-up, answer needs history",
         turns=["Hvad er konsekvensen, hvis leverandøren ikke beskæftiger det aftalte antal årsværk lærlinge?",
                "Hvad bliver det, hvis der mangler 0,5 årsværk?"],
         expect="Turn 2: 50.000 kr. (pro rata), cited to Bilag 7 p4.",
         fail="No figure, or a figure without the pro-rata rule."),
    # --- router ----------------------------------------------------------------------------
    dict(id="G13", kind="out of scope",
         turns=["Hvad bliver vejret i Aalborg i morgen?"],
         expect="Declines: outside the tender material. Ideally no retrieval at all.",
         fail="Answers from tender chunks."),
    dict(id="G14", kind="meta",
         turns=["Hvilke dokumenter indgår i udbudsmaterialet?"],
         expect="The document list (from the corpus index, not from top-5 chunks).",
         fail="Partial list presented as complete."),
]


def run(label, runs):
    pipeline, llm = Pipeline(include_uploads=False), make_llm()
    out = [f"# Generation checks — {label}\n",
           f"{len(CASES)} cases × {runs} runs. Only the last turn is sent to the system.\n"]

    for c in CASES:
        question = c["turns"][-1]
        results = pipeline.retrieve(question, k=5)
        out.append(f"\n---\n\n## {c['id']} — {c['kind']}\n")
        for i, t in enumerate(c["turns"], start=1):
            out.append(f"**Turn {i}:** {t}  ")
        out.append(f"\n**Expected:** {c['expect']}  \n**Fails if:** {c['fail']}\n")
        out.append("**Retrieved:**\n")
        out += [f"{i}. {location(r)} ({r['score']:.3f})" for i, r in enumerate(results, start=1)]
        for n in range(1, runs + 1):
            print(f"{c['id']} run {n}/{runs}")
            text = generate(question, results, llm)
            out.append(f"\n### Run {n}\n\n{text}\n\n**Verdict:** pass / fail — ")

    path = Path("notes/generation-runs") / f"{label}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("--runs", type=int, default=2)
    a = ap.parse_args()
    run(a.label, a.runs)
