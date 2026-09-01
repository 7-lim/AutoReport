"""Extraction IA : besoin metier (francais) -> RapportSpec validee.

Deux modes :
- en ligne  : appel a Gemini (Google AI Studio) avec sortie structuree (JSON schema) ;
- hors-ligne : rejoue les specs de reference de `tests/fixtures/` (aucun reseau).
  C'est le mode par defaut tant qu'aucune cle GEMINI_API_KEY n'est configuree, et
  celui utilise par la suite de tests.
"""

from __future__ import annotations

import json
import logging
import time
from functools import lru_cache

from nlu.config import FIXTURES_DIR, Settings, load_settings
from nlu.dictionary import DataDictionary, load_dictionary, normaliser
from nlu.prompt import construire_prompt
from nlu.schema import RapportSpec
from nlu.validation import ResultatValidation, completer_spec, valider_spec


class ExtractionError(RuntimeError):
    """Echec d'extraction (LLM indisponible, reponse non conforme, stub manquant)."""


# --------------------------------------------------------------------------- #
# Mode hors-ligne : corpus de specs de reference
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _corpus_hors_ligne() -> dict[str, RapportSpec]:
    corpus: dict[str, RapportSpec] = {}
    if not FIXTURES_DIR.exists():
        return corpus
    for chemin in sorted(FIXTURES_DIR.glob("*.json")):
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
        description = donnees.get("description_metier", "")
        spec = donnees.get("spec_attendu")
        if description and spec:
            corpus[normaliser(description)] = RapportSpec.model_validate(spec)
    return corpus


def _extraire_hors_ligne(description: str) -> RapportSpec:
    corpus = _corpus_hors_ligne()
    spec = corpus.get(normaliser(description))
    if spec is None:
        raise ExtractionError(
            "Mode hors-ligne : aucun besoin de reference ne correspond a cette "
            "description. Configurez GEMINI_API_KEY dans .env pour un appel reel, "
            "ou ajoutez une fixture dans tests/fixtures/."
        )
    return spec.model_copy(deep=True)


# --------------------------------------------------------------------------- #
# Mode en ligne : appel Gemini
# --------------------------------------------------------------------------- #
def _nettoyer_json(texte: str) -> str:
    """Retire un eventuel encadrement Markdown ```json ... ``` autour du JSON."""
    t = texte.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def _parser_reponse(reponse) -> RapportSpec | None:
    parsed = getattr(reponse, "parsed", None)
    if isinstance(parsed, RapportSpec):
        return parsed
    if isinstance(parsed, dict):
        try:
            return RapportSpec.model_validate(parsed)
        except Exception:
            return None

    texte = getattr(reponse, "text", None)
    if not texte:
        return None
    try:
        return RapportSpec.model_validate_json(_nettoyer_json(texte))
    except Exception:
        return None


#: erreurs qui condamnent un modele (inutile de reessayer avec lui)
_MOTIFS_MODELE_INDISPONIBLE = (
    "not_found",
    "no longer available",
    "unavailable",
    "high demand",
    "permission_denied",
)

#: quota epuise. Le palier gratuit compte 20 requetes/jour **par modele**
#: (quotaId GenerateRequestsPerDayPerProjectPerModel-FreeTier) : un modele a sec
#: n'implique pas les autres. On passe donc au modele suivant, mais sans jamais
#: re-solliciter un modele deja hors quota (le delai de reinitialisation depasse
#: largement nos reessais).
_MOTIFS_QUOTA = ("resource_exhausted", "exceeded your current quota", "429")


#: attente (secondes) entre deux passages sur la chaine de modeles
_DELAI_REESSAI = 2.0


class QuotaEpuiseError(ExtractionError):
    """Quota de l'API Gemini epuise (palier gratuit)."""


def _modele_indisponible(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(motif in message for motif in _MOTIFS_MODELE_INDISPONIBLE)


def _quota_epuise(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(motif in message for motif in _MOTIFS_QUOTA)


def _appeler_gemini(
    client,
    types,
    modele: str,
    prompt: str,
    temperature: float,
    avec_schema: bool,
    thinking_budget: int | None = None,
):
    """Un appel Gemini. Isole pour pouvoir etre remplace dans les tests."""
    kwargs = {"temperature": temperature, "response_mime_type": "application/json"}
    if avec_schema:
        kwargs["response_schema"] = RapportSpec
    if thinking_budget is not None:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)
    return client.models.generate_content(
        model=modele, contents=prompt, config=types.GenerateContentConfig(**kwargs)
    )


def _extraire_en_ligne(
    description: str,
    dico: DataDictionary,
    settings: Settings,
    trace_appel: dict | None = None,
) -> RapportSpec:
    try:
        from google import genai
        from google.genai import types
    except ModuleNotFoundError as exc:  # pragma: no cover - depend de l'install
        raise ExtractionError(
            "Le paquet 'google-genai' n'est pas installe. "
            "Installez les dependances : pip install -r requirements.txt"
        ) from exc

    # Le SDK emet un avertissement AFC sans rapport avec notre usage.
    for nom in ("google_genai.models", "google.genai.models"):
        logging.getLogger(nom).setLevel(logging.ERROR)

    client = genai.Client(api_key=settings.gemini_api_key)
    prompt = construire_prompt(description, dico)
    incidents: list[str] = []

    # Plusieurs passages sur la chaine de modeles : les 429/503 du palier gratuit
    # sont frequents et transitoires. Pour chaque modele : sortie structuree
    # (response_schema + reflexion configuree), puis repli JSON libre sans
    # reflexion. Un modele indisponible est abandonne pour ce passage.
    hors_quota: set[str] = set()

    for tentative in range(1, max(1, settings.tentatives) + 1):
        for modele in settings.modeles:
            if modele in hors_quota:
                continue  # quota deja epuise pour ce modele : ne pas re-solliciter
            essais = (
                ("structure", True, settings.thinking_budget),
                ("json", False, None),
            )
            for mode, avec_schema, thinking in essais:
                try:
                    reponse = _appeler_gemini(
                        client, types, modele, prompt, settings.temperature,
                        avec_schema, thinking,
                    )
                except Exception as exc:  # pragma: no cover - erreurs reseau / API
                    incidents.append(f"[{tentative}] {modele} / {mode} : {exc}")
                    if _quota_epuise(exc):
                        hors_quota.add(modele)
                        break  # quota du modele epuise -> modele suivant
                    if _modele_indisponible(exc):
                        break  # modele indisponible -> modele suivant
                    continue

                spec = _parser_reponse(reponse)
                if spec is not None:
                    if trace_appel is not None:
                        trace_appel.update(
                            {"modele": modele, "mode": mode, "tentative": tentative,
                             "incidents": list(incidents)}
                        )
                    return spec

                apercu = (getattr(reponse, "text", "") or "")[:600]
                incidents.append(
                    f"[{tentative}] {modele} / {mode} : reponse non conforme : {apercu!r}"
                )

        if hors_quota >= set(settings.modeles):
            break  # tous les modeles a sec : reessayer ne sert a rien
        if tentative < settings.tentatives:
            time.sleep(_DELAI_REESSAI * tentative)

    if trace_appel is not None:
        trace_appel["incidents"] = list(incidents)

    if hors_quota >= set(settings.modeles):
        raise QuotaEpuiseError(
            "Quota de l'API Gemini epuise sur tous les modeles "
            f"({', '.join(settings.modeles)}).\n"
            "Le palier gratuit Google AI Studio est limite a 20 requetes/jour et par "
            "modele.\n"
            "Options : attendre la reinitialisation, ajouter des modeles dans "
            "GEMINI_MODELES_SECOURS, utiliser une autre cle, ou travailler hors-ligne "
            "(--offline / AUTOREPORT_OFFLINE=1).\n"
            "Detail : " + (incidents[-1] if incidents else "")
        )

    raise ExtractionError(
        "Extraction Gemini impossible apres "
        f"{settings.tentatives} passage(s) sur : {', '.join(settings.modeles)}\n- "
        + "\n- ".join(incidents)
    )


# --------------------------------------------------------------------------- #
# API publique
# --------------------------------------------------------------------------- #
def extraire_spec(
    description: str,
    *,
    settings: Settings | None = None,
    dico: DataDictionary | None = None,
    offline: bool | None = None,
    trace_appel: dict | None = None,
) -> RapportSpec:
    """Extrait une RapportSpec (completee, non encore validee) d'un besoin metier.

    `offline=None` -> suit la configuration (`Settings.offline`).
    `offline=True` -> force le corpus de reference (aucun reseau).
    `offline=False` -> force l'appel Gemini (echoue si pas de cle).

    `trace_appel` : dict optionnel rempli avec le modele reellement utilise, le
    mode ("structure"/"json") et les incidents rencontres.
    """
    if not description or not description.strip():
        raise ExtractionError("Description metier vide.")

    settings = settings or load_settings()
    dico = dico or load_dictionary()
    hors_ligne = settings.offline if offline is None else offline

    if hors_ligne:
        spec = _extraire_hors_ligne(description)
        if trace_appel is not None:
            trace_appel.update({"modele": None, "mode": "hors-ligne", "incidents": []})
    else:
        if not settings.gemini_api_key:
            raise ExtractionError(
                "Aucune cle GEMINI_API_KEY configuree : impossible d'appeler Gemini. "
                "Renseignez .env ou utilisez le mode hors-ligne (offline=True)."
            )
        spec = _extraire_en_ligne(description, dico, settings, trace_appel)

    return completer_spec(spec)


def extraire_et_valider(
    description: str,
    *,
    settings: Settings | None = None,
    dico: DataDictionary | None = None,
    offline: bool | None = None,
    trace_appel: dict | None = None,
) -> tuple[RapportSpec, ResultatValidation]:
    """Extrait puis valide contre le dictionnaire.

    Renvoie (spec, resultat). `resultat.ok` est faux si la spec reference un
    champ inexistant.
    """
    dico = dico or load_dictionary()
    spec = extraire_spec(
        description, settings=settings, dico=dico, offline=offline, trace_appel=trace_appel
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
