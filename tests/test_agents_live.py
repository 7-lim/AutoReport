"""Run reel du mode agent sur le besoin 1 (Groq).

Ignore par defaut. 2 a 4 appels :  pytest -m live tests/test_agents_live.py
"""

from __future__ import annotations

import json

import pytest

from agents import orchestrer, rendre_trace_agent
from nlu.config import FIXTURES_DIR, Settings, lire_cles
from nlu.dictionary import load_dictionary

pytestmark = pytest.mark.live

GROQ = "groq:openai/gpt-oss-120b"


def test_agent_besoin_1_groq(tmp_path):
    cles = lire_cles()
    if not cles.get("groq"):
        pytest.skip("pas de cle Groq")
    fixture = json.loads(
        next(FIXTURES_DIR.glob("01_*.json")).read_text(encoding="utf-8"))
    settings = Settings(modele=GROQ, cles=cles, tentatives=1, max_appels=6)
    res = orchestrer(fixture["description_metier"], dico=load_dictionary(), settings=settings)
    trace = "\n".join(rendre_trace_agent(res))
    (tmp_path / "trace_agent.md").write_text(trace, encoding="utf-8")
    assert res.ok, res.message_echec()
    attendu = fixture["spec_attendu"]
    assert set(attendu["kpis"]) <= set(res.spec.kpis)
    assert res.appels <= 6
    assert "cle-" not in trace and "gsk_" not in trace
