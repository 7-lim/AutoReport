"""Extraction IA : besoin metier (francais) -> RapportSpec validee."""

from __future__ import annotations

from nlu import llm
from nlu.config import Settings, load_settings
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.prompt import construire_prompt
from nlu.schema import RapportSpec
from nlu.validation import ResultatValidation, completer_spec, valider_spec


class ExtractionError(RuntimeError):
    """Echec d'extraction (LLM indisponible, reponse non conforme, stub manquant)."""


# --------------------------------------------------------------------------- #
# Appel LLM (couche commune : nlu/llm.py)
# --------------------------------------------------------------------------- #
class QuotaEpuiseError(ExtractionError):
    """Quota epuise sur tous les modeles de la chaine (paliers gratuits)."""


def _nettoyer_json(texte: str) -> str:
    """Retire un eventuel encadrement Markdown ```json ... ``` autour du JSON."""
    t = texte.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def extraire_depuis_prompt(
    prompt: str,
    *,
    settings: Settings,
    session: llm.SessionLLM | None = None,
    trace_appel: dict | None = None,
) -> RapportSpec:
    """Envoie un prompt deja construit (extraction ou correction) et renvoie la
    spec completee. Erreurs LLM converties en ExtractionError / QuotaEpuiseError."""
    try:
        spec = llm.generer_structure(
            prompt, RapportSpec, settings=settings, session=session, trace=trace_appel
        )
    except llm.QuotaEpuiseError as exc:
        raise QuotaEpuiseError(str(exc)) from exc
    except llm.AppelLLMError as exc:
        raise ExtractionError(f"Extraction impossible : {exc}") from exc
    return completer_spec(spec)


def verifier_cle(settings: Settings) -> None:
    """Leve ExtractionError si aucun modele de la chaine n'a de cle."""
    if not settings.peut_appeler_llm:
        raise ExtractionError(
            "Aucune cle API configuree (GROQ_API_KEY ou GEMINI_API_KEY) : "
            "impossible d'appeler un LLM."
        )


# --------------------------------------------------------------------------- #
# API publique
# --------------------------------------------------------------------------- #
def extraire_spec(
    description: str,
    *,
    settings: Settings | None = None,
    dico: DataDictionary | None = None,
    trace_appel: dict | None = None,
    session: llm.SessionLLM | None = None,
) -> RapportSpec:
    """Extrait une RapportSpec (completee, non encore validee) d'un besoin metier.

    `trace_appel` : dict optionnel rempli avec le fournisseur et le modele qui ont
    repondu, le nombre d'appels et les incidents rencontres.
    `session` : etat LLM partage (budget, modeles hors quota) entre plusieurs appels.
    """
    if not description or not description.strip():
        raise ExtractionError("Description metier vide.")

    settings = settings or load_settings()
    dico = dico or load_dictionary()
    verifier_cle(settings)
    return extraire_depuis_prompt(
        construire_prompt(description, dico),
        settings=settings, session=session, trace_appel=trace_appel,
    )


def extraire_et_valider(
    description: str,
    *,
    settings: Settings | None = None,
    dico: DataDictionary | None = None,
    trace_appel: dict | None = None,
) -> tuple[RapportSpec, ResultatValidation]:
    """Extrait puis valide contre le dictionnaire.

    Renvoie (spec, resultat). `resultat.ok` est faux si la spec reference un
    champ inexistant.
    """
    dico = dico or load_dictionary()
    spec = extraire_spec(
        description, settings=settings, dico=dico, trace_appel=trace_appel
    )
    return spec, valider_spec(spec, dico)


# --------------------------------------------------------------------------- #
# Trace lisible (accompagne le futur fichier PBIP)
# --------------------------------------------------------------------------- #
def trace_lisible(spec: RapportSpec, dico: DataDictionary | None = None) -> str:
    """Rend la spec sous forme de texte francais lisible par un humain."""
    dico = dico or load_dictionary()
    lignes: list[str] = []

    lignes.append("BESOIN REFORMULE")
    lignes.append(f"  {spec.reformulation}")
    lignes.append("")
    lignes.append("TITRE DU RAPPORT")
    lignes.append(f"  {spec.titre_rapport}")
    lignes.append("")

    lignes.append("KPIs (mesures)")
    if not spec.kpis:
        lignes.append("  (aucun)")
    for cle in spec.kpis:
        m = dico.get_mesure(cle)
        if m:
            lignes.append(f"  - {m.nom}  [{cle}]  -- {m.description}")
        else:
            lignes.append(f"  - {cle}  [INCONNU DU DICTIONNAIRE]")
    lignes.append("")

    lignes.append("DIMENSIONS")
    if not spec.dimensions:
        lignes.append("  (aucune)")
    for champ in spec.dimensions:
        d = dico.get_dimension(champ)
        if d:
            vals = ", ".join(v.libelle for v in d.valeurs)
            suffixe = f"  (valeurs : {vals})" if vals else ""
            lignes.append(f"  - {d.libelle}  [{champ}]{suffixe}")
        else:
            lignes.append(f"  - {champ}  [INCONNU DU DICTIONNAIRE]")
    lignes.append("")

    lignes.append("FILTRES")
    if not spec.filtres:
        lignes.append("  (aucun)")
    for f in spec.filtres:
        d = dico.get_dimension(f.champ)
        libelle = d.libelle if d else f.champ
        op = f.operateur.value if hasattr(f.operateur, "value") else f.operateur
        lignes.append(f"  - {libelle}  {op}  {', '.join(f.valeurs) or '(sans valeur)'}")
    lignes.append("")

    lignes.append("VISUALISATIONS")
    if not spec.visualisations:
        lignes.append("  (aucune)")
    for i, v in enumerate(spec.visualisations, start=1):
        vtype = v.type.value if hasattr(v.type, "value") else v.type
        lignes.append(f'  {i}. {vtype} -- "{v.titre}"')
        noms_mes = [dico.get_mesure(m).nom if dico.get_mesure(m) else m for m in v.mesures]
        lignes.append(f"       mesure(s) : {', '.join(noms_mes) or '(aucune)'}")
        if v.axe:
            d = dico.get_dimension(v.axe)
            lignes.append(f"       axe       : {d.libelle if d else v.axe}")
        if v.legende:
            d = dico.get_dimension(v.legende)
            lignes.append(f"       legende   : {d.libelle if d else v.legende}")

    return "\n".join(lignes)
