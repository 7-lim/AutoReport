"""Couche unique d'acces aux LLM (Groq, Gemini...), via Pydantic AI.

Tout appel LLM du projet passe par `generer_structure(prompt, schema)` : envoie un
prompt, renvoie une instance validee du schema Pydantic demande.

- Chaine de modeles : `Settings.modeles` (principal puis secours, tous
  fournisseurs confondus), parcourue par le `FallbackModel` de Pydantic AI. Un
  modele en erreur d'API (quota, debit, indisponible, delai depasse) passe la
  main au suivant.
- Un modele hors quota n'est plus sollicite pendant la session (`SessionLLM`) :
  le delai de reinitialisation des paliers gratuits depasse nos reessais.
- Sortie structuree native (schema JSON impose par le fournisseur), avec un
  reessai si la reponse ne valide pas le schema.
- Budget : chaque requete envoyee a un modele compte dans la session ; au-dela
  de `Settings.max_appels`, `BudgetLLMEpuise`.
- La construction d'un modele est isolee dans `_construire_modele` : les tests
  et le harnais d'evaluation la remplacent (aucun appel reseau).

Seuls le prompt (besoin + dictionnaire) part vers le LLM ; les cles ne sont
jamais ecrites dans une trace ni un incident.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel

from nlu.config import Settings, fournisseur_de, load_settings, normaliser_modele

# Pas de banniere ni de verification de version (requete reseau) au premier appel.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

if TYPE_CHECKING:  # pragma: no cover
    from pydantic_ai.models import Model

T = TypeVar("T", bound=BaseModel)

#: attente (secondes) entre deux passages sur la chaine de modeles
_DELAI_REESSAI = 2.0

#: reessais quand la reponse ne valide pas le schema (meme requete + erreurs)
_REESSAIS_SORTIE = 1


class AppelLLMError(RuntimeError):
    """Appel LLM impossible (pas de cle, modeles indisponibles, reponse non conforme)."""


class QuotaEpuiseError(AppelLLMError):
    """Quota epuise sur tous les modeles de la chaine."""


class BudgetLLMEpuise(AppelLLMError):
    """Budget d'appels LLM de la session atteint (AUTOREPORT_MAX_APPELS)."""


@dataclass
class Jetons:
    """Jetons consommes, tels que les fournisseurs les declarent.

    Chez Groq, les jetons d'entree servis depuis le cache (prefixe identique :
    instructions, outils) ne comptent pas dans les limites : `comptes` est ce qui
    pese sur le quota (entree hors cache + sortie)."""

    entree: int = 0
    cache: int = 0
    sortie: int = 0

    def ajouter(self, usage: Any) -> None:
        self.entree += getattr(usage, "input_tokens", 0) or 0
        self.cache += getattr(usage, "cache_read_tokens", 0) or 0
        self.sortie += getattr(usage, "output_tokens", 0) or 0

    def __add__(self, autre: "Jetons") -> "Jetons":
        return Jetons(self.entree + autre.entree, self.cache + autre.cache,
                      self.sortie + autre.sortie)

    def __bool__(self) -> bool:
        return bool(self.entree or self.sortie)

    @property
    def comptes(self) -> int:
        return self.entree - self.cache + self.sortie

    def lisible(self) -> str:
        return (f"{self.entree} en entree (dont {self.cache} en cache), {self.sortie} en "
                f"sortie : {self.comptes} hors cache")


@dataclass
class SessionLLM:
    """Etat partage par les appels LLM d'une execution."""

    max_appels: int | None = None
    #: requetes envoyees aux modeles (reussies ou non)
    appels: int = 0
    #: modeles a ne plus solliciter (quota epuise)
    hors_quota: set[str] = field(default_factory=set)
    incidents: list[str] = field(default_factory=list)
    #: modeles ayant repondu, dans l'ordre ("fournisseur:modele")
    reponses: list[str] = field(default_factory=list)
    #: modele de la derniere requete envoyee
    dernier_modele: str | None = None
    tentative: int = 1
    #: jetons des reponses recues
    jetons: Jetons = field(default_factory=Jetons)


# --------------------------------------------------------------------------- #
# Description des erreurs (jamais le message complet du serveur)
# --------------------------------------------------------------------------- #
_LIBELLES_HTTP = {
    400: "requete refusee",
    401: "cle refusee",
    402: "credits epuises",
    403: "acces refuse",
    404: "modele introuvable",
    413: "requete trop longue",
    429: "limite de debit",
    500: "erreur serveur",
    502: "erreur serveur",
    503: "modele sature",
    504: "delai depasse",
}

#: indices d'un quota journalier (et non d'une limite par minute)
_MOTIFS_QUOTA_JOUR = (
    "per day",
    "(rpd)",
    "(tpd)",
    "daily",
    "exceeded your current quota",
    "resource_exhausted",
)

#: au-dela de ce delai d'attente annonce, une limite vaut quota epuise pour la session
_ATTENTE_MAX_S = 300.0


def quota_epuise(exc: BaseException) -> bool:
    """Vrai si le modele ne repondra plus pendant cette execution (quota)."""
    from pydantic_ai.exceptions import ModelQuotaExceededError

    if isinstance(exc, ModelQuotaExceededError):
        return True
    if getattr(exc, "status_code", None) not in (402, 429):
        return False
    if getattr(exc, "status_code", None) == 402:
        return True
    attente = getattr(exc, "retry_after", None)
    if attente is not None and attente > _ATTENTE_MAX_S:
        return True
    message = str(exc).lower()
    return any(motif in message for motif in _MOTIFS_QUOTA_JOUR)


def decrire_erreur(exc: BaseException) -> str:
    """Erreur d'API resumee (code et nature). Le message du serveur n'est pas
    recopie : il peut contenir des identifiants du compte."""
    from pydantic_ai.exceptions import ModelRequestTimeout

    if isinstance(exc, ModelRequestTimeout):
        return f"delai depasse ({exc.timeout:g} s)"
    code = getattr(exc, "status_code", None)
    if isinstance(code, int):
        libelle = "quota epuise" if quota_epuise(exc) else _LIBELLES_HTTP.get(code, "erreur")
        return f"{code} {libelle}"
    if quota_epuise(exc):
        return "quota epuise"
    return type(exc).__name__


# --------------------------------------------------------------------------- #
# Modeles
# --------------------------------------------------------------------------- #
def _construire_modele(nom: str, settings: Settings) -> Model:
    """Instancie le modele Pydantic AI de `nom` ("fournisseur:modele").

    Isole pour etre remplace dans les tests et par le harnais d'evaluation.
    Aucune requete n'est envoyee ici.
    """
    nom = normaliser_modele(nom)
    fournisseur, _, modele = nom.partition(":")
    cle = settings.cle_pour(nom)
    if fournisseur == "groq":
        from pydantic_ai.models.groq import GroqModel
        from pydantic_ai.providers.groq import GroqProvider

        return GroqModel(modele, provider=GroqProvider(api_key=cle))
    if fournisseur == "google":
        from google.genai.types import HttpRetryOptions
        from pydantic_ai.models.google import GoogleModel
        from pydantic_ai.providers.google import GoogleProvider

        # google-genai 3 reessaie seul les 429/5xx (5 tentatives) : un quota
        # journalier epuise bloquerait alors jusqu'au delai. La chaine de
        # modeles gere deja ces erreurs.
        return GoogleModel(
            modele,
            provider=GoogleProvider(api_key=cle, retry_options=HttpRetryOptions(attempts=1)),
        )
    raise AppelLLMError(
        f"fournisseur inconnu {fournisseur!r} dans {nom!r} (connus : groq, google)"
    )


def _modele_compte(modele: Model, nom: str, session: SessionLLM) -> Model:
    """Enveloppe `modele` : verifie le budget et compte chaque requete."""
    from pydantic_ai.models.wrapper import WrapperModel

    class ModeleCompte(WrapperModel):
        async def request(self, *args: Any, **kwargs: Any):
            if session.max_appels is not None and session.appels >= session.max_appels:
                raise BudgetLLMEpuise(
                    f"budget de {session.max_appels} appel(s) LLM atteint "
                    "(AUTOREPORT_MAX_APPELS)"
                )
            session.appels += 1
            session.dernier_modele = nom
            reponse = await super().request(*args, **kwargs)
            session.reponses.append(nom)
            session.jetons.ajouter(getattr(reponse, "usage", None))
            return reponse

    return ModeleCompte(modele)


def _reglages_requete(settings: Settings) -> dict[str, Any]:
    reglages: dict[str, Any] = {
        "temperature": settings.temperature,
        "request_timeout": settings.delai_s,
    }
    if settings.thinking_budget == 0:
        reglages["thinking"] = False  # au plus bas si le modele ne peut pas la couper
    elif settings.thinking_budget is not None:
        reglages["thinking"] = True
    return reglages


def _executer(
    agent: Any,
    noms: list[str],
    prompt: str,
    deps: Any,
    message_history: list[Any] | None,
    settings: Settings,
    session: SessionLLM,
) -> Any:
    """Un passage de `agent` sur `noms` via FallbackModel. Renvoie le resultat du run."""
    from pydantic_ai.exceptions import ModelAPIError
    from pydantic_ai.models.fallback import FallbackModel

    def sur_erreur(exc: Exception) -> bool:
        if not isinstance(exc, ModelAPIError):
            return False  # budget, interruption du harnais... : remonte tel quel
        nom = session.dernier_modele or "?"
        session.incidents.append(f"[{session.tentative}] {nom} : {decrire_erreur(exc)}")
        if quota_epuise(exc):
            session.hors_quota.add(nom)
        return True

    modeles = [_modele_compte(_construire_modele(n, settings), n, session) for n in noms]
    return agent.run_sync(
        prompt,
        model=FallbackModel(*modeles, fallback_on=sur_erreur),
        deps=deps,
        message_history=message_history,
        model_settings=_reglages_requete(settings),
    )


@dataclass
class ResultatAgentLLM:
    """Resultat d'un run d'agent sur la chaine de modeles."""

    sortie: Any
    #: etat (deps) du run qui a abouti
    deps: Any
    #: conversation complete, a repasser en `message_history` pour la poursuivre
    messages: list[Any]
    #: "fournisseur:modele" de la derniere reponse
    modele: str
    #: requetes envoyees pendant ce run (reessais et replis compris)
    appels: int


def executer_agent(
    agent: Any,
    prompt: str,
    *,
    nouvelles_deps: Callable[[], Any] | None = None,
    message_history: list[Any] | None = None,
    settings: Settings | None = None,
    session: SessionLLM | None = None,
    trace: dict | None = None,
) -> ResultatAgentLLM:
    """Lance un agent Pydantic AI (sans modele fixe) sur la chaine de modeles.

    - repli entre modeles sur erreur d'API, modele hors quota ecarte pour la
      session, budget d'appels, delai par requete (voir le module) ;
    - reponse non conforme malgre les reessais (schema, outil) : on relance le
      run sur le modele suivant ;
    - `nouvelles_deps` fournit un etat neuf a chaque relance : un run abandonne
      ne doit pas laisser ses modifications (visuels ajoutes...) au suivant.

    `trace` (optionnel) recoit : fournisseur, modele, tentative, appels,
    incidents. Leve `QuotaEpuiseError`, `BudgetLLMEpuise` ou `AppelLLMError`.
    """
    from pydantic_ai.exceptions import (
        FallbackExceptionGroup,
        ModelAPIError,
        UnexpectedModelBehavior,
    )

    settings = settings or load_settings()
    session = session if session is not None else SessionLLM(max_appels=settings.max_appels)
    chaine = list(settings.modeles_utilisables)
    if not chaine:
        raise AppelLLMError(
            "Aucune cle API pour les modeles configures "
            f"({', '.join(settings.modeles)}) : renseigner GROQ_API_KEY ou "
            "GEMINI_API_KEY (voir .env.example)."
        )
    appels_avant = session.appels
    incidents_avant = len(session.incidents)

    def remplir_trace(**valeurs: Any) -> None:
        if trace is not None:
            trace.update(
                appels=session.appels - appels_avant,
                incidents=session.incidents[incidents_avant:],
                **valeurs,
            )

    for tentative in range(1, max(1, settings.tentatives) + 1):
        session.tentative = tentative
        non_conformes: set[str] = set()  # modeles ecartes pour ce passage
        while restants := [
            n for n in chaine if n not in session.hors_quota and n not in non_conformes
        ]:
            deps = nouvelles_deps() if nouvelles_deps is not None else None
            try:
                resultat = _executer(
                    agent, restants, prompt, deps, message_history, settings, session
                )
            except UnexpectedModelBehavior as exc:
                # reponse hors schema ou outil mal appele malgre les reessais
                nom = session.dernier_modele or restants[0]
                session.incidents.append(
                    f"[{tentative}] {nom} : reponse non conforme ({exc.message[:120]})"
                )
                non_conformes.add(nom)
                continue
            except (FallbackExceptionGroup, ModelAPIError):
                break  # tous les modeles restants en erreur (incidents deja notes)
            nom = session.reponses[-1]
            fournisseur, _, modele = nom.partition(":")
            remplir_trace(fournisseur=fournisseur, modele=modele, mode="structure",
                          tentative=tentative)
            return ResultatAgentLLM(
                sortie=resultat.output,
                deps=deps,
                messages=resultat.all_messages(),
                modele=nom,
                appels=session.appels - appels_avant,
            )

        if set(chaine) <= session.hors_quota:
            break  # tous les modeles a sec : reessayer ne sert a rien
        if tentative < settings.tentatives:
            time.sleep(_DELAI_REESSAI * tentative)

    remplir_trace()
    incidents = session.incidents[incidents_avant:]
    if set(chaine) <= session.hors_quota:
        raise QuotaEpuiseError(
            f"Quota epuise sur tous les modeles ({', '.join(chaine)}).\n"
            "Paliers gratuits : Groq ~100 requetes/jour par modele, Gemini 20/jour "
            "par modele.\nOptions : attendre la reinitialisation, ajouter des modeles "
            "dans AUTOREPORT_MODELES_SECOURS ou utiliser une autre cle.\n"
            "Detail : " + (incidents[-1] if incidents else "")
        )
    raise AppelLLMError(
        f"Appel LLM impossible apres {settings.tentatives} passage(s) sur : "
        f"{', '.join(chaine)}\n- " + "\n- ".join(incidents or ["(aucun detail)"])
    )


def generer_structure(
    prompt: str,
    schema: type[T],
    *,
    settings: Settings | None = None,
    session: SessionLLM | None = None,
    trace: dict | None = None,
) -> T:
    """Envoie `prompt` a la chaine de modeles et renvoie une instance de `schema`
    (sortie structuree native, un reessai si la reponse ne valide pas).

    `trace` (optionnel) recoit : fournisseur, modele, tentative, appels,
    incidents. Leve `QuotaEpuiseError` si tous les modeles sont hors quota,
    `BudgetLLMEpuise` si le budget est atteint, `AppelLLMError` sinon.
    """
    from pydantic_ai import Agent, NativeOutput

    agent = Agent(output_type=NativeOutput(schema), retries=_REESSAIS_SORTIE)
    return executer_agent(
        agent, prompt, settings=settings, session=session, trace=trace
    ).sortie


# --------------------------------------------------------------------------- #
# Outils pour le rejeu (harnais d'evaluation) et les tests
# --------------------------------------------------------------------------- #
def prompt_utilisateur(messages: list[Any]) -> str:
    """Premier prompt utilisateur d'une conversation (identique aux reessais)."""
    from pydantic_ai.messages import ModelRequest, UserPromptPart

    for message in messages:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    return part.content
    return ""


def contenu_de_reponse(reponse: Any) -> dict[str, Any] | str:
    """Sortie portee par une ModelResponse : objet JSON si possible, texte sinon."""
    import json

    from pydantic_ai.messages import TextPart, ToolCallPart

    textes: list[str] = []
    for part in reponse.parts:
        if isinstance(part, ToolCallPart):
            return part.args_as_dict()
        if isinstance(part, TextPart):
            textes.append(part.content)
    texte = "".join(textes)
    try:
        objet = json.loads(texte)
    except ValueError:
        return texte
    return objet if isinstance(objet, dict) else texte


def construire_reponse(contenu: dict[str, Any] | str, parametres: Any, nom_modele: str) -> Any:
    """ModelResponse qui porte `contenu` comme sortie, sous la forme attendue par
    la requete (`parametres` : ModelRequestParameters) : texte JSON en sortie
    native, appel de l'outil de sortie sinon."""
    import json

    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart

    outils = list(getattr(parametres, "output_tools", None) or [])
    if getattr(parametres, "output_mode", None) == "tool" and outils and isinstance(contenu, dict):
        part: Any = ToolCallPart(outils[0].name, contenu)
    else:
        texte = contenu if isinstance(contenu, str) else json.dumps(contenu, ensure_ascii=False)
        part = TextPart(texte)
    return ModelResponse(parts=[part], model_name=nom_modele)


def modele_lisible(nom: str) -> str:
    """'groq:openai/gpt-oss-120b' -> 'Groq (openai/gpt-oss-120b)'."""
    fournisseur, _, modele = normaliser_modele(nom).partition(":")
    noms = {"groq": "Groq", "google": "Gemini"}
    return f"{noms.get(fournisseur, fournisseur)} ({modele})"


__all__ = [
    "AppelLLMError",
    "BudgetLLMEpuise",
    "QuotaEpuiseError",
    "SessionLLM",
    "ResultatAgentLLM",
    "decrire_erreur",
    "executer_agent",
    "fournisseur_de",
    "generer_structure",
    "modele_lisible",
    "quota_epuise",
]
