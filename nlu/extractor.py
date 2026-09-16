"""Extraction IA : besoin metier (francais) -> RapportSpec validee."""

from __future__ import annotations

import logging
import time

from nlu.config import Settings, load_settings
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.prompt import construire_prompt
from nlu.schema import RapportSpec
from nlu.validation import ResultatValidation, completer_spec, valider_spec


class ExtractionError(RuntimeError):
    """Echec d'extraction (LLM indisponible, reponse non conforme, stub manquant)."""


# --------------------------------------------------------------------------- #
# Appel Gemini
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
            "GEMINI_MODELES_SECOURS ou utiliser une autre cle.\n"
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
    trace_appel: dict | None = None,
) -> RapportSpec:
    """Extrait une RapportSpec (completee, non encore validee) d'un besoin metier.

    `trace_appel` : dict optionnel rempli avec le modele reellement utilise, le
    mode ("structure"/"json") et les incidents rencontres.
    """
    if not description or not description.strip():
        raise ExtractionError("Description metier vide.")

    settings = settings or load_settings()
    dico = dico or load_dictionary()
    if not settings.gemini_api_key:
        raise ExtractionError("Aucune cle GEMINI_API_KEY configuree : impossible d'appeler Gemini.")
    spec = _extraire_en_ligne(description, dico, settings, trace_appel)

    return completer_spec(spec)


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
