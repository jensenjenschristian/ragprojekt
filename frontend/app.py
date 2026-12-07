"""Streamlit front end. Talks to the API over HTTP only; never imports src/.
Run (with the API already running):  streamlit run frontend/app.py"""
import json
import os

import httpx
import streamlit as st

API = os.environ.get("RAG_API", "http://localhost:8000")


def events(question, k):
    """Read the server's event stream and yield (event name, data) pairs."""
    with httpx.stream("POST", f"{API}/query/stream",
                      json={"question": question, "k": k}, timeout=60) as r:
        r.raise_for_status()
        event = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[len("event: "):]
            elif line.startswith("data: "):
                yield event, json.loads(line[len("data: "):])


st.title("Udbudsmateriale: spørg dokumenterne")
question = st.text_input("Spørgsmål")
k = st.slider("Antal kilder", 1, 10, 5)

if st.button("Spørg") and question.strip():
    got = {"sources": [], "done": None, "error": None}

    def answer_text():
        """Pass answer text through to the page; keep the other events for afterwards."""
        for event, data in events(question, k):
            if event == "token":
                yield data
            elif event in ("sources", "done"):
                got[event] = data
            elif event == "error":
                got["error"] = data["message"]

    try:
        st.write_stream(answer_text())
    except httpx.ConnectError:
        st.error(f"Kan ikke nå API'et på {API}. Kører uvicorn?")
        st.stop()

    if got["error"]:
        st.error(got["error"])

    st.subheader("Kilder")
    for i, s in enumerate(got["sources"], start=1):
        loc = f"{s['source']}, side {s['page']}"
        if s.get("section"):
            loc += f", {s['section']}"
        if s.get("delaftale"):
            loc += f", delaftale {s['delaftale']}"
        with st.expander(f"[{i}] {loc}  (score {s['score']:.2f})"):
            st.write(s["text"])

    if got["done"]:
        d = got["done"]
        st.caption(f"Hentning {d['retrieval_s']} s · første ord {d['first_token_s']} s "
                   f"· i alt {d['total_s']} s · {d.get('reranker', '')}")