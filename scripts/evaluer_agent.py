"""Harnais d'evaluation : un mode de generation sur les 10 besoins de reference.

    python scripts/evaluer_agent.py --mode pipeline                  # rejeu, aucun appel reseau
    python scripts/evaluer_agent.py --mode pipeline --enregistrer    # appels reels, sauvegardes
    python scripts/evaluer_agent.py --mode pipeline --enregistrer --fixtures 1,4

Pour chaque besoin : spec valide, binding OK, schema PBIR OK, tours de
correction, appels LLM, pertinence par rapport a la spec attendue, temps.
Tableau : out/evaluation_<mode>_<date>.md ; rapports generes et traces :
out/evaluation_<mode>_<date>/.

Reponses LLM :
- rejeu (defaut) : servies depuis tests/enregistrements/ (une fiche par besoin,
  indexee par l'empreinte du prompt). Aucun appel reseau.
- --enregistrer : rejoue ce qui est deja enregistre, n'appelle le vrai LLM que
  pour les prompts sans reponse et sauvegarde ces reponses (jamais de cle API),
  dans la limite de --max-appels-reels.

Un mode = une fonction de EXECUTEURS : `pipeline` (une extraction),
`correction` (boucle d'auto-correction, Phase 1), `agent` (Concepteur + Critique,
Phase 2). `modification` (Phase 6) a ses propres cas, tests/fixtures/modifications/ :
un rapport de depart, une demande, la spec attendue ; il mesure en plus si la
modification est appliquee et si le reste est inchange (enregistrements dans
tests/enregistrements/modifications/). `mesures` (Phase 7) evalue l'agent des
mesures seul sur tests/fixtures/mesures/ : une mesure proposee quand le
dictionnaire ne couvre pas le besoin (controles du dictionnaire passes, colonnes
attendues utilisees), aucune sinon (enregistrements dans
tests/enregistrements/mesures/).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from generator import GenerationError, generer_rapport  # noqa: E402
from generator.pbir import Valideur, valideur_pbir_microsoft  # noqa: E402
from nlu import correction, extractor, llm  # noqa: E402
from nlu.binding import champs_depuis_source  # noqa: E402
from nlu.config import FIXTURES_DIR, Settings, fournisseur_de, load_settings  # noqa: E402
from nlu.dictionary import DataDictionary, load_dictionary  # noqa: E402
from nlu.schema import RapportSpec  # noqa: E402
from nlu.validation import valider_spec  # noqa: E402

MODES = ("pipeline", "correction", "agent", "modification", "mesures")
MODE_MODIFICATION = "modification"
MODE_MESURES = "mesures"
PHASE_DES_MODES: dict[str, str] = {}
DOSSIER_ENREGISTREMENTS = RACINE / "tests" / "enregistrements"
CHAMPS_MODELE_DEFAUT = FIXTURES_DIR / "champs_modele_telco.txt"
#: cas du mode modification, et sous-dossier de leurs enregistrements
DOSSIER_MODIFICATIONS = FIXTURES_DIR / "modifications"
SOUS_DOSSIER_MODIFICATIONS = "modifications"
#: cas du mode mesures, et sous-dossier de leurs enregistrements
DOSSIER_MESURES = FIXTURES_DIR / "mesures"
SOUS_DOSSIER_MESURES = "mesures"
#: 2 : reponses d'agent (appels d'outils) gardees en entier dans `message`
FORMAT_FICHE = 2


@dataclass(frozen=True)
class Jeu:
    """Jeu de besoins des modes pipeline, correction et agent : besoins de reference,
    dictionnaire, champs du modele pour le binding, sous-dossier des enregistrements."""

    besoins: Path
    dictionnaire: Path | None = None  # None : dictionnaire par defaut (Telco)
    champs: Path | None = CHAMPS_MODELE_DEFAUT
    sous_dossier: str = ""
    #: modele semantique (<Nom>.SemanticModel) lu a la place du dictionnaire JSON :
    #: il donne aussi les champs du binding
    modele: Path | None = None

    @property
    def source(self) -> Path | None:
        """Ce qui decrit le modele : le modele lui-meme, sinon le dictionnaire JSON."""
        return self.modele or self.dictionnaire


JEU_DEFAUT = "telco"
JEUX: dict[str, Jeu] = {
    JEU_DEFAUT: Jeu(besoins=FIXTURES_DIR),
    # modele a plusieurs tables (clients, usage, operateurs), calque sur TelecomChurn
    "telecomchurn": Jeu(
        besoins=FIXTURES_DIR / "telecomchurn",
        dictionnaire=FIXTURES_DIR / "dictionnaire_multi_tables.json",
        champs=FIXTURES_DIR / "telecomchurn" / "champs_modele.txt",
        sous_dossier="telecomchurn",
    ),
    # 5 besoins Telco ecrits en anglais, memes specs attendues : le rapport suit la
    # langue du besoin (nlu/langue.py)
    "telco-en": Jeu(besoins=FIXTURES_DIR / "telco_en", sous_dossier="telco_en"),
    # memes besoins, mais le modele Power BI lu directement (structure seule, sans CSV)
    "telecomchurn-modele": Jeu(
        besoins=FIXTURES_DIR / "telecomchurn",
        modele=FIXTURES_DIR / "modele_tmdl" / "TelecomChurn.SemanticModel",
        champs=None,
        sous_dossier="telecomchurn_modele",
    ),
}


def dico_du_jeu(jeu: Jeu) -> DataDictionary:
    """Dictionnaire du jeu : lu depuis le modele semantique ou le fichier JSON."""
    if jeu.modele is not None:
        from nlu.modele_semantique import charger_modele

        return charger_modele(jeu.modele).dico
    return load_dictionary(jeu.dictionnaire) if jeu.dictionnaire else load_dictionary()


def champs_du_jeu(jeu: Jeu) -> list[str] | None:
    """Champs reels du binding : ceux du modele semantique, sinon le fichier du jeu."""
    if jeu.modele is not None:
        from nlu.modele_semantique import charger_modele

        return charger_modele(jeu.modele).champs
    return (champs_depuis_source(str(jeu.champs)) or None) if jeu.champs else None
PLAFOND_APPELS_REELS = 15

STATUT_OK = "ok"
STATUT_ECHEC = "echec"
STATUT_SANS_ENREGISTREMENT = "sans_enregistrement"
STATUT_BUDGET = "budget_atteint"


# --------------------------------------------------------------------------- #
# Erreurs
# --------------------------------------------------------------------------- #
class InterruptionEvaluation(BaseException):
    """Arrete l'execution d'un besoin : signal du harnais, pas une erreur d'API.

    Derive de BaseException, comme les exceptions de controle de pytest, pour
    traverser les `except Exception` de la chaine de repli de l'extracteur : une
    reponse manquante ne doit pas faire essayer tous les modeles de secours.
    """


class EnregistrementManquant(InterruptionEvaluation):
    """Rejeu : aucune reponse enregistree pour ce prompt."""


class BudgetAtteint(InterruptionEvaluation):
    """Enregistrement : plafond d'appels reels atteint."""


class CleDetectee(RuntimeError):
    """Une cle API apparait dans un enregistrement : ecriture refusee."""


class ModeIndisponible(ValueError):
    """Mode d'evaluation pas encore implemente."""


# --------------------------------------------------------------------------- #
# Fiches d'enregistrement (tests/enregistrements/<fixture>.json)
# --------------------------------------------------------------------------- #
class ReponseEnregistree(BaseModel):
    """Une reponse LLM enregistree. Ni la cle API, ni le prompt complet."""

    fournisseur: str
    modele: str
    sortie: str = Field(description="Forme de sortie demandee : 'native' (schema JSON impose) ou 'tool'.")
    duree_s: float
    enregistre_le: str
    fin_du_prompt: str = Field(default="", description="Fin du prompt, pour relire la fiche.")
    incidents: list[str] | None = Field(
        default=None,
        description="Erreurs d'API rencontrees pour ce prompt avant cette reponse "
        "(code et nature seulement, jamais le message du serveur).",
    )
    reponse: dict[str, Any] | None = Field(default=None, description="Reponse, si objet JSON.")
    texte: str | None = Field(default=None, description="Reponse brute, sinon.")
    message: dict[str, Any] | None = Field(
        default=None,
        description="Reponse complete (ModelResponse serialisee), pour les requetes avec "
        "outils : plusieurs appels d'outils par reponse.",
    )

class FicheEnregistrement(BaseModel):
    """Reponses d'un besoin : empreinte du prompt -> reponses, dans l'ordre d'appel."""

    format: int = FORMAT_FICHE
    fixture: int
    nom: str
    reponses: dict[str, list[ReponseEnregistree]] = Field(default_factory=dict)


def empreinte(prompt: str) -> str:
    """Empreinte courte d'un prompt : cle de rejeu, partagee entre les modes."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]


def texte_empreinte(messages: list, parametres: Any) -> str:
    """Ce qui identifie une conversation : le premier prompt utilisateur, et pour
    un agent ses instructions et ses outils (un changement d'instructions ou
    d'outils doit invalider les reponses enregistrees). Sans instructions ni
    outils (pipeline, correction), c'est le prompt seul."""
    prompt = llm.prompt_utilisateur(messages)
    instructions = next((getattr(m, "instructions", None) for m in messages
                         if getattr(m, "instructions", None)), None)
    outils = [*(getattr(parametres, "function_tools", None) or []),
              *(getattr(parametres, "output_tools", None) or [])]
    if not instructions and not getattr(parametres, "function_tools", None):
        return prompt
    definitions = [
        {"nom": t.name, "description": t.description, "parametres": t.parameters_json_schema}
        for t in outils
    ]
    entete = json.dumps({"instructions": instructions, "outils": definitions},
                        ensure_ascii=False, sort_keys=True)
    return f"{entete}\n{prompt}"


#: motifs de cles API reconnaissables (Google AI Studio, Groq, style OpenAI, xAI)
_MOTIFS_CLE = (
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bxai-[A-Za-z0-9]{20,}"),
)


def verifier_absence_de_cle(texte: str) -> None:
    """Leve CleDetectee si une cle configuree ou un motif de cle apparait dans `texte`."""
    for nom, valeur in os.environ.items():
        valeur = valeur.strip()
        if nom.upper().endswith("_API_KEY") and len(valeur) >= 8 and valeur in texte:
            raise CleDetectee(f"la valeur de {nom} apparait dans l'enregistrement : ecriture refusee")
    for motif in _MOTIFS_CLE:
        if motif.search(texte):
            raise CleDetectee("motif de cle API dans l'enregistrement : ecriture refusee")


def chemin_fiche(dossier: Path, chemin_fixture: Path) -> Path:
    return dossier / chemin_fixture.name


def charger_fiche(dossier: Path, chemin_fixture: Path, fixture: dict) -> FicheEnregistrement:
    chemin = chemin_fiche(dossier, chemin_fixture)
    if chemin.exists():
        return FicheEnregistrement.model_validate_json(chemin.read_text(encoding="utf-8"))
    return FicheEnregistrement(fixture=fixture["id"], nom=fixture["nom"])


def sauvegarder_fiche(fiche: FicheEnregistrement, chemin: Path) -> None:
    texte = json.dumps(
        fiche.model_dump(mode="json", exclude_none=True), ensure_ascii=False, indent=2
    ) + "\n"
    verifier_absence_de_cle(texte)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")


# --------------------------------------------------------------------------- #
# Rejeu / enregistrement des appels LLM
# --------------------------------------------------------------------------- #
@dataclass
class Budget:
    """Plafond d'appels reels pour toute une execution du harnais."""

    plafond: int
    utilises: int = 0


def _sortie(parametres: Any) -> str:
    """Forme de sortie demandee au modele : 'native' (schema JSON impose), 'tool'..."""
    return str(getattr(parametres, "output_mode", None) or "native")


def decrire_incident(exc: BaseException) -> str:
    """Incident d'API resume (code HTTP et nature). Le message du serveur n'est pas
    recopie : il peut contenir des identifiants du compte."""
    return llm.decrire_erreur(exc)


class Enregistreur:
    """Fait passer les requetes LLM d'un besoin par les enregistrements.

    Chaque modele construit par `nlu.llm._construire_modele` est enveloppe. Une
    requete est d'abord servie par les reponses enregistrees pour le prompt, dans
    l'ordre. Ensuite : en rejeu (`enregistrer` faux), le besoin est interrompu ;
    en enregistrement, le vrai modele est appele et sa reponse gardee. Les
    erreurs d'API (429, 503...) ne sont pas rejouees ni comptees comme appels
    (un appel compte quand un modele repond, c'est ce qui consomme le quota) ;
    elles sont notees, resumees, sur la reponse qui les suit.
    """

    def __init__(
        self,
        fiche: FicheEnregistrement,
        *,
        enregistrer: bool = False,
        budget: Budget | None = None,
    ) -> None:
        self.fiche = fiche
        self.enregistrer = enregistrer
        self.budget = budget
        self._servies: dict[str, int] = {}
        self.appels = 0
        self.appels_reels = 0
        self.duree_rejouee = 0.0
        self.modeles: list[str] = []
        self.jetons = llm.Jetons()
        self.incidents: list[str] = []
        self._incidents_en_attente: dict[str, list[str]] = {}
        self.modifiee = False

    def envelopper(self, nom: str, reel: Any) -> Any:
        """Modele Pydantic AI qui passe par cet enregistreur ; `reel` n'est
        sollicite qu'en enregistrement, pour un prompt sans reponse."""
        from pydantic_ai.models.wrapper import WrapperModel

        enregistreur = self

        class ModeleEnregistre(WrapperModel):
            async def request(self, messages, model_settings, model_request_parameters):
                return await enregistreur.requete(
                    nom, self.wrapped, messages, model_settings, model_request_parameters
                )

        return ModeleEnregistre(reel)

    async def requete(self, nom: str, reel: Any, messages, reglages, parametres) -> Any:
        fournisseur, _, modele = nom.partition(":")
        prompt = llm.prompt_utilisateur(messages)
        cle = empreinte(texte_empreinte(messages, parametres))
        deja = self._servies.get(cle, 0)
        enregistrees = self.fiche.reponses.get(cle, [])
        if deja < len(enregistrees):
            rep = enregistrees[deja]
            self._servies[cle] = deja + 1
            self.appels += 1
            self.duree_rejouee += rep.duree_s
            self.modeles.append(rep.modele)
            self.incidents.extend(rep.incidents or [])
            if rep.message is not None:
                from pydantic_ai.messages import ModelMessagesTypeAdapter

                reponse = ModelMessagesTypeAdapter.validate_python([rep.message])[0]
                self.jetons.ajouter(reponse.usage)
                return reponse
            contenu = rep.reponse if rep.reponse is not None else (rep.texte or "")
            return llm.construire_reponse(contenu, parametres, rep.modele)

        if not self.enregistrer:
            raise EnregistrementManquant(
                f"aucune reponse enregistree pour le prompt {cle} : le prompt ou le "
                "dictionnaire a change, ou ce besoin n'a jamais ete enregistre "
                "(relancer avec --enregistrer)"
            )
        if self.budget is not None and self.budget.utilises >= self.budget.plafond:
            raise BudgetAtteint(
                f"plafond de {self.budget.plafond} appel(s) reel(s) atteint (--max-appels-reels)"
            )

        debut = time.perf_counter()
        try:
            reponse = await reel.request(messages, reglages, parametres)
        except Exception as exc:
            incident = f"{modele} / {_sortie(parametres)} : {decrire_incident(exc)}"
            self._incidents_en_attente.setdefault(cle, []).append(incident)
            self.incidents.append(incident)
            raise
        duree = time.perf_counter() - debut
        if self.budget is not None:
            self.budget.utilises += 1
        self.appels += 1
        self.appels_reels += 1
        self.modeles.append(modele)
        self.jetons.ajouter(getattr(reponse, "usage", None))
        if getattr(parametres, "function_tools", None):
            # agent : reponse gardee en entier (plusieurs appels d'outils)
            from pydantic_ai.messages import ModelMessagesTypeAdapter

            message = ModelMessagesTypeAdapter.dump_python([reponse], mode="json")[0]
            contenu: dict[str, Any] | str | None = None
        else:
            message = None
            contenu = llm.contenu_de_reponse(reponse)
        self.fiche.reponses.setdefault(cle, []).append(
            ReponseEnregistree(
                fournisseur=fournisseur,
                modele=modele,
                sortie="outils" if message is not None else _sortie(parametres),
                duree_s=round(duree, 2),
                enregistre_le=date.today().isoformat(),
                fin_du_prompt=prompt.strip()[-160:],
                incidents=self._incidents_en_attente.pop(cle, None),
                reponse=contenu if isinstance(contenu, dict) else None,
                texte=contenu if isinstance(contenu, str) else None,
                message=message,
            )
        )
        self._servies[cle] = deja + 1
        self.modifiee = True
        return reponse


@contextmanager
def brancher(enregistreur: Enregistreur) -> Iterator[None]:
    """Fait passer les modeles construits par la couche LLM par `enregistreur`."""
    original = llm._construire_modele

    def construire(nom: str, settings: Settings) -> Any:
        return enregistreur.envelopper(nom, original(nom, settings))

    llm._construire_modele = construire
    try:
        yield
    finally:
        llm._construire_modele = original


def reglages_rejeu(settings: Settings | None = None) -> Settings:
    """Reglages du rejeu : la chaine de modeles configuree (le premier modele de
    la chaine sert les reponses), cles factices, un seul passage. Aucune requete
    ne part : seuls les enregistrements repondent."""
    settings = settings or load_settings()
    return replace(
        settings,
        cles={fournisseur_de(m): "rejeu-sans-reseau" for m in settings.modeles},
        tentatives=1,
    )


# --------------------------------------------------------------------------- #
# Modes evalues
# --------------------------------------------------------------------------- #
@dataclass
class ResultatMode:
    """Ce qu'un mode renvoie au harnais."""

    #: None pour le mode mesures (pas de rapport)
    spec: RapportSpec | None
    tours_correction: int = 0
    #: lignes ajoutees aux Details du tableau (tours de correction...)
    notes: list[str] = field(default_factory=list)
    #: mode mesures : resultat de l'agent des mesures
    mesures: Any = None


#: (besoin, dictionnaire, reglages, champs reels du modele) -> resultat
Executeur = Callable[[str, DataDictionary, Settings, "list[str] | None"], ResultatMode]


def executer_pipeline(
    description: str, dico: DataDictionary, settings: Settings, champs: list[str] | None
) -> ResultatMode:
    """Chemin historique : une extraction, sans boucle de correction."""
    return ResultatMode(spec=extractor.extraire_spec(description, settings=settings, dico=dico))


def executer_correction(
    description: str, dico: DataDictionary, settings: Settings, champs: list[str] | None
) -> ResultatMode:
    """Boucle d'auto-correction (Phase 1) : le premier tour envoie le prompt du
    pipeline, et rejoue donc ses enregistrements."""
    res = correction.extraire_avec_correction(
        description, dico=dico, champs_reels=champs, settings=settings
    )
    notes = [
        f"correction : tour {t.numero} : {p}" for t in res.tours for p in t.problemes
    ]
    notes += [
        f"correction : tour {t.numero} change {c}" for t in res.tours for c in t.changements
    ]
    if not res.ok:
        notes.append(f"correction : {res.message_echec().splitlines()[0]}")
    return ResultatMode(spec=res.spec, tours_correction=res.tours_correction, notes=notes)


def executer_agent_mode(
    description: str, dico: DataDictionary, settings: Settings, champs: list[str] | None
) -> ResultatMode:
    """Agents : Analyste (sans questions : hypotheses), Concepteur + Critique (revue
    LLM comprise). La Critique ne valide pas les schemas PBIR (le harnais le fait
    apres, sur le rapport genere)."""
    from agents import orchestrer

    res = orchestrer(description, dico=dico, champs_reels=champs, settings=settings)
    return ResultatMode(spec=res.spec, tours_correction=res.tours_correction,
                        notes=_notes_agent(res))


def _notes_agent(res: Any) -> list[str]:
    notes = [f"agent : hypothese : {h}" for h in res.etat.hypotheses]
    notes += [f"agent : boucle {b.numero} ({o or '?'}) : {c}" for b in res.etat.boucles
              for c, o in zip(b.correctifs, b.origines or [""] * len(b.correctifs))]
    notes += [f"agent : boucle {b.numero} change {c}"
              for b in res.etat.boucles for c in b.changements]
    if not res.ok:
        notes.append(f"agent : {res.message_echec().splitlines()[0]}")
    return notes


def executer_modification(
    fixture: dict, dico: DataDictionary, settings: Settings, champs: list[str] | None
) -> ResultatMode:
    """Mode modification (Phase 6), par le meme chemin que `--modifier` : le rapport
    de depart est genere puis relu (generator.lecture), et les agents appliquent la
    demande (sans Analyste ni revue LLM). La regeneration finale est faite par le
    harnais, comme pour les autres modes."""
    import tempfile

    from agents import orchestrer
    from generator import decrire_modifications, lire_rapport

    depart = RapportSpec.model_validate(fixture["spec_depart"])
    with tempfile.TemporaryDirectory() as dossier:
        rapport = generer_rapport(depart, dico=dico, sortie=dossier, nom_rapport="depart",
                                  champs_modele=champs)
        lu = lire_rapport(rapport.dossier, dico, champs_modele=champs)
    if lu.ignores:
        raise GenerationError(f"relecture incomplete du rapport de depart : {lu.ignores}")
    res = orchestrer(fixture["demande"], dico=dico, champs_reels=champs, settings=settings,
                     analyser=False, revue=False, spec_depart=lu.spec)
    notes = _notes_agent(res)
    notes += [f"modification : {m}" for m in decrire_modifications(lu.spec, res.spec)]
    return ResultatMode(spec=res.spec, tours_correction=res.tours_correction, notes=notes)


def executer_mesures(
    fixture: dict, dico: DataDictionary, settings: Settings, champs: list[str] | None
) -> ResultatMode:
    """Mode mesures (Phase 7) : l'agent des mesures seul sur le besoin, avec son
    budget (AUTOREPORT_MAX_APPELS_MESURES), sans validation sur un modele. Un cas peut
    donner son dictionnaire (`dictionnaire`, chemin depuis la racine du depot)."""
    from agents.mesures import proposer_mesures

    dico = dictionnaire_du_cas(fixture, dico)
    session = llm.SessionLLM(max_appels=settings.max_appels_mesures)
    res = proposer_mesures(fixture["description_metier"], dico, settings=settings,
                           session=session)
    notes = [f"mesures : {etape} : {bilan}" for etape, bilan in res.evenements]
    for m in res.mesures:
        p = m.proposition
        notes.append(f"mesures : {p.cle} ({m.statut}) = {' '.join(p.expression_dax.split())}")
        notes += [f"mesures : {p.cle} : erreur : {e}" for e in m.erreurs]
    if res.erreur_llm:
        notes.append(f"mesures : erreur LLM : {res.erreur_llm.splitlines()[0]}")
    return ResultatMode(spec=None, tours_correction=max(0, len(res.modeles) - 1), notes=notes,
                        mesures=res)


EXECUTEURS: dict[str, Executeur] = {
    "pipeline": executer_pipeline,
    "correction": executer_correction,
    "agent": executer_agent_mode,
}
#: modes evaluables : EXECUTEURS (un besoin), modification et mesures (leurs cas)
MODES_DISPONIBLES = (*EXECUTEURS, MODE_MODIFICATION, MODE_MESURES)


def _executer(mode: str, fixture: dict, dico: DataDictionary, settings: Settings,
              champs: list[str] | None) -> ResultatMode:
    if mode == MODE_MODIFICATION:
        return executer_modification(fixture, dico, settings, champs)
    if mode == MODE_MESURES:
        return executer_mesures(fixture, dico, settings, champs)
    return EXECUTEURS[mode](fixture["description_metier"], dico, settings, champs)


# --------------------------------------------------------------------------- #
# Mesures
# --------------------------------------------------------------------------- #
@dataclass
class LigneEvaluation:
    id: int
    nom: str
    statut: str = STATUT_OK
    message: str = ""
    spec_valide: bool | None = None
    erreurs: list[str] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)
    rapport_genere: bool = False
    binding_ok: bool | None = None
    pbir_ok: bool | None = None
    pbir_detail: str = ""
    tours_correction: int | None = None
    appels_llm: int = 0
    appels_reels: int = 0
    pertinence: tuple[float, float, float] | None = None
    ecarts: list[str] = field(default_factory=list)
    temps_s: float = 0.0
    modeles: list[str] = field(default_factory=list)
    incidents: list[str] = field(default_factory=list)
    #: jetons declares par le fournisseur (reponses d'agent ; 0 pour le format 1)
    jetons: llm.Jetons = field(default_factory=llm.Jetons)
    notes: list[str] = field(default_factory=list)
    #: mode modification : la demande est appliquee / le reste est inchange
    modification_ok: bool | None = None
    reste_ok: bool | None = None
    #: mode mesures : propositions, retenues ; attendu (proposition ou aucune),
    #: controles passes, colonnes attendues utilisees
    mesures_proposees: int | None = None
    mesures_retenues: int | None = None
    mesures_attendu_ok: bool | None = None
    mesures_controles_ok: bool | None = None
    mesures_colonnes_ok: bool | None = None


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def _types(spec: RapportSpec) -> set[str]:
    return {str(getattr(v.type, "value", v.type)) for v in spec.visualisations}


def comparer(
    attendu: RapportSpec, obtenu: RapportSpec
) -> tuple[tuple[float, float, float], list[str]]:
    """Pertinence (indice de Jaccard) sur les KPIs, les dimensions et les types de
    visuel, et ecarts lisibles."""
    paires = (
        ("kpis", set(attendu.kpis), set(obtenu.kpis)),
        ("dimensions", set(attendu.dimensions), set(obtenu.dimensions)),
        ("visuels", _types(attendu), _types(obtenu)),
    )
    k, d, v = (jaccard(a, o) for _, a, o in paires)
    ecarts = [f"{nom} attendu={sorted(a)} obtenu={sorted(o)}" for nom, a, o in paires if a != o]
    return (k, d, v), ecarts


def _elements(spec: RapportSpec, *, titres: bool) -> Counter:
    """Visuels (type, mesures, axe, legende ; titre si `titres`) et filtres d'une
    spec, comparables d'une spec a l'autre ("dans" a une valeur = "egal")."""
    from nlu.dictionary import normaliser

    elements: Counter = Counter()
    for v in spec.visualisations:
        elements[("visuel", str(getattr(v.type, "value", v.type)), tuple(v.mesures),
                  v.axe or "", v.legende or "", v.titre if titres else "")] += 1
    for f in spec.filtres:
        op = str(getattr(f.operateur, "value", f.operateur))
        if op == "dans" and len(f.valeurs) == 1:
            op = "egal"
        elements[("filtre", f.champ, op, tuple(normaliser(x) for x in f.valeurs))] += 1
    return elements


def _lisible(element: tuple) -> str:
    if element[0] == "filtre":
        _, champ, op, valeurs = element
        return f"filtre {champ} {op} {'/'.join(valeurs)}"
    _, vtype, mesures, axe, legende, titre = element
    texte = f"{vtype}({', '.join(mesures)}{f' par {axe}' if axe else ''}{f' / {legende}' if legende else ''})"
    return f"{texte} {titre!r}" if titre else texte


def evaluer_modification(
    depart: RapportSpec, attendu: RapportSpec, obtenu: RapportSpec, *, titres: bool = False
) -> tuple[bool, bool, list[str]]:
    """(modification appliquee, reste inchange, ecarts) pour un cas du mode
    modification, sur les visuels et filtres (titres compares si `titres`).

    Appliquee : ce que la demande ajoute est present, ce qu'elle retire est absent.
    Reste inchange : ce que la demande garde est toujours la, et rien d'autre n'est
    apparu (un element absent du depart comme de l'attendu)."""
    d, a, o = (_elements(s, titres=titres) for s in (depart, attendu, obtenu))
    ajoutes, retires, gardes = a - d, d - a, d & a
    manquants = [x for x in ajoutes if o[x] < a[x]]
    en_trop = [x for x in retires if o[x] > a[x]]
    perdus = [x for x in gardes if o[x] < gardes[x]]
    apparus = [x for x in o if x not in a and x not in d]
    ecarts = [f"modification non faite : manque {_lisible(x)}" for x in manquants]
    ecarts += [f"modification non faite : reste {_lisible(x)}" for x in en_trop]
    ecarts += [f"reste modifie : perdu {_lisible(x)}" for x in perdus]
    ecarts += [f"reste modifie : en plus {_lisible(x)}" for x in apparus]
    return not manquants and not en_trop, not perdus and not apparus, ecarts





def executer_mode(
    fixture: dict,
    *,
    mode: str,
    dico: DataDictionary,
    settings: Settings,
    enregistreur: Enregistreur,
    champs: list[str] | None = None,
) -> tuple[LigneEvaluation, ResultatMode | None]:
    """Execute le mode sur un besoin, appels LLM branches sur `enregistreur`."""
    ligne = LigneEvaluation(id=fixture["id"], nom=fixture["nom"])
    resultat: ResultatMode | None = None
    debut = time.perf_counter()
    try:
        with brancher(enregistreur):
            resultat = _executer(mode, fixture, dico, settings, champs)
    except EnregistrementManquant as exc:
        ligne.statut, ligne.message = STATUT_SANS_ENREGISTREMENT, str(exc)
    except BudgetAtteint as exc:
        ligne.statut, ligne.message = STATUT_BUDGET, str(exc)
    except extractor.ExtractionError as exc:
        ligne.statut, ligne.message = STATUT_ECHEC, str(exc).splitlines()[0]
    except Exception as exc:  # noqa: BLE001 - un besoin en echec n'arrete pas l'evaluation
        ligne.statut, ligne.message = STATUT_ECHEC, f"{type(exc).__name__} : {exc}"
    duree_mode = time.perf_counter() - debut

    ligne.temps_s = round(duree_mode + enregistreur.duree_rejouee, 2)
    ligne.appels_llm = enregistreur.appels
    ligne.appels_reels = enregistreur.appels_reels
    ligne.modeles = list(enregistreur.modeles)
    ligne.jetons = enregistreur.jetons
    ligne.incidents = list(enregistreur.incidents)
    if resultat is not None:
        ligne.tours_correction = resultat.tours_correction
        ligne.notes = list(resultat.notes)
    return ligne, resultat


def verifier_resultat(
    ligne: LigneEvaluation,
    resultat: ResultatMode,
    fixture: dict,
    *,
    dico: DataDictionary,
    champs: list[str] | None,
    dossier_rapports: Path,
    valideur_pbir: Valideur,
) -> None:
    """Controles deterministes sur la spec produite : validation, pertinence,
    generation, binding, schemas PBIR."""
    spec = resultat.spec
    validation = valider_spec(spec, dico)
    ligne.spec_valide = validation.ok
    ligne.erreurs = [str(p) for p in validation.erreurs]
    ligne.avertissements = [str(p) for p in validation.avertissements]
    attendu = RapportSpec.model_validate(fixture["spec_attendu"])
    ligne.pertinence, ligne.ecarts = comparer(attendu, spec)
    if "spec_depart" in fixture:
        ligne.modification_ok, ligne.reste_ok, ecarts = evaluer_modification(
            RapportSpec.model_validate(fixture["spec_depart"]), attendu, spec,
            titres=bool(fixture.get("comparer_titres")),
        )
        ligne.ecarts += ecarts
    if not validation.ok:
        return  # generer_rapport refuse une spec invalide : erreurs deja listees

    try:
        # nom court : le generateur repete le nom (dossier + page) dans les chemins,
        # et Windows refuse les chemins de plus de 260 caracteres
        rapport = generer_rapport(
            spec, dico=dico, sortie=dossier_rapports, nom_rapport=f"{fixture['id']:02d}",
            champs_modele=champs,
        )
    except GenerationError as exc:
        ligne.pbir_detail = f"generation impossible : {exc}"
        return
    ligne.rapport_genere = True
    if rapport.binding is not None:
        ligne.binding_ok = rapport.binding.ok
    ligne.pbir_ok, ligne.pbir_detail = valideur_pbir(rapport.dossier)


def dictionnaire_du_cas(fixture: dict, defaut: DataDictionary) -> DataDictionary:
    """Dictionnaire d'un cas de mesures : `dictionnaire` s'il est donne, sinon `defaut`."""
    chemin = fixture.get("dictionnaire")
    return load_dictionary(RACINE / chemin) if chemin else defaut


def verifier_mesures(ligne: LigneEvaluation, resultat: ResultatMode, fixture: dict) -> None:
    """Mode mesures : une proposition retenue quand il en faut une (controles passes,
    colonnes attendues utilisees, rangee dans `table_attendue` si le cas la donne),
    aucune proposition sinon."""
    from agents.mesures import colonnes_utilisees, structure_modele, table_rangement

    res = resultat.mesures
    retenues = res.retenues
    ligne.mesures_proposees = len(res.mesures)
    ligne.mesures_retenues = len(retenues)
    if fixture.get("aucune_attendue"):
        ligne.mesures_attendu_ok = not res.mesures
        if res.mesures:
            ligne.ecarts.append("aucune mesure attendue : le dictionnaire couvre le besoin")
        return
    ligne.mesures_attendu_ok = bool(retenues)
    ligne.mesures_controles_ok = bool(res.mesures) and len(retenues) == len(res.mesures)
    utilisees = {c for m in retenues for c in colonnes_utilisees(m.proposition.expression_dax)}
    attendues = set(fixture.get("colonnes_attendues", []))
    ligne.mesures_colonnes_ok = bool(retenues) and attendues <= utilisees
    if not ligne.mesures_colonnes_ok:
        ligne.ecarts.append(f"colonnes attendues={sorted(attendues)} utilisees={sorted(utilisees)}")
    table_attendue = fixture.get("table_attendue")
    if table_attendue and retenues:
        structure = structure_modele(dictionnaire_du_cas(fixture, load_dictionary()))
        tables = sorted({table_rangement(m.proposition, structure) for m in retenues})
        if tables != [table_attendue]:
            ligne.mesures_colonnes_ok = False
            ligne.ecarts.append(f"table attendue={table_attendue} rangee dans={tables}")


def charger_fixtures_metier(
    ids: list[int] | None = None, *, dossier: Path = FIXTURES_DIR
) -> list[tuple[Path, dict]]:
    """(chemin, contenu) des besoins de reference (ou des cas de `dossier`), dans
    l'ordre des ids demandes."""
    tout = [
        (chemin, json.loads(chemin.read_text(encoding="utf-8")))
        for chemin in sorted(dossier.glob("[0-9]*.json"))
    ]
    if not ids:
        return tout
    par_id = {f["id"]: (c, f) for c, f in tout}
    inconnus = [i for i in ids if i not in par_id]
    if inconnus:
        raise ValueError(f"fixture(s) inconnue(s) : {inconnus} (disponibles : {sorted(par_id)})")
    return [par_id[i] for i in ids]


def charger_fixtures(
    mode: str, ids: list[int] | None = None, jeu: str = JEU_DEFAUT
) -> list[tuple[Path, dict]]:
    """Cas du mode : besoins de reference du jeu, ou cas de modification / de mesures."""
    if mode == MODE_MODIFICATION:
        return charger_fixtures_metier(ids, dossier=DOSSIER_MODIFICATIONS)
    if mode == MODE_MESURES:
        return charger_fixtures_metier(ids, dossier=DOSSIER_MESURES)
    return charger_fixtures_metier(ids, dossier=JEUX[jeu].besoins)


def evaluer(
    fixtures: list[tuple[Path, dict]],
    *,
    mode: str,
    enregistrer: bool,
    dico: DataDictionary,
    champs: list[str] | None,
    dossier_enregistrements: Path,
    dossier_rapports: Path,
    valideur_pbir: Valideur,
    plafond_appels_reels: int = PLAFOND_APPELS_REELS,
    settings: Settings | None = None,
    afficher: Callable[[str], None] = print,
) -> list[LigneEvaluation]:
    """Evalue `mode` sur chaque besoin. En enregistrement, les nouvelles reponses
    sont sauvegardees juste apres chaque besoin, avant les controles."""
    if mode not in MODES_DISPONIBLES:
        raise ModeIndisponible(
            f"mode {mode!r} pas encore disponible ({PHASE_DES_MODES.get(mode, 'inconnu')})"
        )
    if mode == MODE_MODIFICATION:
        dossier_enregistrements = dossier_enregistrements / SOUS_DOSSIER_MODIFICATIONS
    elif mode == MODE_MESURES:
        dossier_enregistrements = dossier_enregistrements / SOUS_DOSSIER_MESURES
    if settings is None:
        settings = load_settings() if enregistrer else reglages_rejeu()
    if enregistrer and not settings.peut_appeler_llm:
        raise ValueError(
            "--enregistrer : aucune cle API pour les modeles configures "
            "(GROQ_API_KEY, GEMINI_API_KEY : voir .env.example)"
        )

    budget = Budget(plafond_appels_reels)
    lignes: list[LigneEvaluation] = []
    for i, (chemin, fixture) in enumerate(fixtures, start=1):
        fiche = charger_fiche(dossier_enregistrements, chemin, fixture)
        enregistreur = Enregistreur(fiche, enregistrer=enregistrer, budget=budget)
        ligne, resultat = executer_mode(
            fixture, mode=mode, dico=dico, settings=settings, enregistreur=enregistreur,
            champs=champs,
        )
        if enregistreur.modifiee:
            sauvegarder_fiche(fiche, chemin_fiche(dossier_enregistrements, chemin))
        if resultat is not None and mode == MODE_MESURES:
            verifier_mesures(ligne, resultat, fixture)
        elif resultat is not None:
            verifier_resultat(
                ligne, resultat, fixture, dico=dico, champs=champs,
                dossier_rapports=dossier_rapports, valideur_pbir=valideur_pbir,
            )
        lignes.append(ligne)
        afficher(_resume_console(i, len(fixtures), ligne, mode))
    return lignes


# --------------------------------------------------------------------------- #
# Restitution
# --------------------------------------------------------------------------- #
def _oui_non(valeur: bool | None) -> str:
    if valeur is None:
        return "—"
    return "oui" if valeur else "non"


def _cellule_spec(ligne: LigneEvaluation) -> str:
    if ligne.statut == STATUT_SANS_ENREGISTREMENT:
        return "sans enregistrement"
    if ligne.statut == STATUT_BUDGET:
        return "budget atteint"
    if ligne.statut == STATUT_ECHEC:
        return "échec"
    return "oui" if ligne.spec_valide else f"non ({len(ligne.erreurs)} erreur(s))"


def _cellule_pbir(ligne: LigneEvaluation) -> str:
    if not ligne.rapport_genere:
        return "—"
    return "n/d" if ligne.pbir_ok is None else _oui_non(ligne.pbir_ok)


def _pertinence_txt(p: tuple[float, ...] | None) -> str:
    return " / ".join(f"{x:.2f}" for x in p) if p else "—"


def _resume_console(i: int, n: int, ligne: LigneEvaluation, mode: str = "") -> str:
    reels = f" (dont {ligne.appels_reels} réel(s))" if ligne.appels_reels else ""
    incidents = f"  {len(ligne.incidents)} incident(s) API" if ligne.incidents else ""
    if mode == MODE_MESURES:
        return (
            f"[{i:2d}/{n}] {ligne.nom:<38} {_cellule_mesures(ligne):<22} "
            f"attendu {_oui_non(ligne.mesures_attendu_ok):<3}  controles "
            f"{_oui_non(ligne.mesures_controles_ok):<3}  colonnes {_oui_non(ligne.mesures_colonnes_ok):<3}  "
            f"appels {ligne.appels_llm}{reels}  {ligne.temps_s:.1f} s{incidents}"
        )
    return (
        f"[{i:2d}/{n}] {ligne.nom:<38} spec {_cellule_spec(ligne):<19} "
        f"binding {_oui_non(ligne.binding_ok):<3}  PBIR {_cellule_pbir(ligne):<3}  "
        f"appels {ligne.appels_llm}{reels}  {ligne.temps_s:.1f} s{incidents}"
    )


def _cellule_mesures(ligne: LigneEvaluation) -> str:
    if ligne.statut != STATUT_OK or ligne.mesures_proposees is None:
        return _cellule_spec(ligne)
    return f"{ligne.mesures_proposees} proposée(s), {ligne.mesures_retenues} retenue(s)"


def _tableau_mesures(lignes: list[LigneEvaluation]) -> list[str]:
    """Tableau du mode mesures."""
    entete = ("#", "Besoin", "Propositions", "Attendu", "Contrôles du dictionnaire",
              "Colonnes attendues", "Corrections", "Appels LLM", "Temps (s)")
    L = ["| " + " | ".join(entete) + " |", "|" + "|".join("---" for _ in entete) + "|"]
    for l in lignes:
        L.append("| " + " | ".join([
            f"{l.id:02d}", l.nom, _cellule_mesures(l), _oui_non(l.mesures_attendu_ok),
            _oui_non(l.mesures_controles_ok), _oui_non(l.mesures_colonnes_ok),
            "—" if l.tours_correction is None else str(l.tours_correction),
            str(l.appels_llm), f"{l.temps_s:.1f}",
        ]) + " |")
    L.append("| " + " | ".join([
        "", "**Total**", str(sum(l.mesures_proposees or 0 for l in lignes)),
        f"**{_total_oui(lignes, 'mesures_attendu_ok')}**",
        _total_oui(lignes, "mesures_controles_ok"), _total_oui(lignes, "mesures_colonnes_ok"),
        str(sum(l.tours_correction or 0 for l in lignes)),
        str(sum(l.appels_llm for l in lignes)), f"{sum(l.temps_s for l in lignes):.1f}",
    ]) + " |")
    L.append("")
    L.append("- *Attendu* : au moins une mesure retenue quand le dictionnaire ne couvre pas "
             "le besoin ; aucune proposition quand il le couvre.")
    L.append("- *Contrôles du dictionnaire* : toutes les propositions passent les contrôles "
             "déterministes (colonnes et mesures connues, valeurs stockées, syntaxe).")
    L.append("- *Colonnes attendues* : les mesures retenues utilisent les colonnes du cas.")
    L.append("- *Corrections* : appels de correction après la première proposition. "
             "Pas de validation sur un modèle Power BI ici (voir `pytest -m mcp_powerbi`).")
    L.append("")
    return L


def _relatif(chemin: Path) -> str:
    try:
        return chemin.resolve().relative_to(RACINE).as_posix()
    except ValueError:
        return chemin.as_posix()


def evaluees(lignes: list[LigneEvaluation]) -> list[LigneEvaluation]:
    """Besoins reellement evalues (un echec d'extraction compte ; un rejeu
    impossible ou un plafond atteint, non)."""
    return [l for l in lignes if l.statut in (STATUT_OK, STATUT_ECHEC)]


def _ligne_totaux(lignes: list[LigneEvaluation]) -> list[str]:
    faites = evaluees(lignes)
    binding = [l.binding_ok for l in lignes if l.binding_ok is not None]
    pbir = [l.pbir_ok for l in lignes if l.pbir_ok is not None]
    scores = [l.pertinence or (0.0, 0.0, 0.0) for l in faites]
    moyenne = tuple(sum(s[i] for s in scores) / len(scores) for i in range(3)) if scores else None
    return [
        "",
        "**Total**",
        f"**{sum(1 for l in faites if l.spec_valide)}/{len(faites)}**",
        f"{sum(binding)}/{len(binding)}" if binding else "—",
        f"{sum(pbir)}/{len(pbir)}" if pbir else "—",
        str(sum(l.tours_correction or 0 for l in lignes)),
        str(sum(l.appels_llm for l in lignes)),
        _pertinence_txt(moyenne),
        f"{sum(l.temps_s for l in lignes):.1f}",
    ]


def _total_oui(lignes: list[LigneEvaluation], attribut: str) -> str:
    valeurs = [getattr(l, attribut) for l in lignes if getattr(l, attribut) is not None]
    return f"{sum(valeurs)}/{len(valeurs)}" if valeurs else "—"


def rendre_markdown(
    lignes: list[LigneEvaluation],
    *,
    mode: str,
    enregistrer: bool,
    jour: str,
    commande: str,
    source_champs: str | None,
    nb_champs: int,
    dossier_rapports: Path,
    dossier_enregistrements: Path,
    jeu: str = JEU_DEFAUT,
) -> str:
    reels = sum(l.appels_reels for l in lignes)
    rejoues = sum(l.appels_llm for l in lignes) - reels
    if enregistrer:
        source = f"enregistrement : {reels} appel(s) réel(s), {rejoues} réponse(s) rejouée(s)"
    else:
        source = f"rejeu de `{_relatif(dossier_enregistrements)}/` (aucun appel réseau)"
    modeles = Counter(m for l in lignes for m in l.modeles)
    non_evalues = len(lignes) - len(evaluees(lignes))

    titre_jeu = "" if jeu == JEU_DEFAUT else f" — jeu `{jeu}`"
    L = [f"# Évaluation AutoReport — mode `{mode}`{titre_jeu} — {jour}", ""]
    if jeu != JEU_DEFAUT and JEUX[jeu].source is not None:
        nature = "modèle sémantique" if JEUX[jeu].modele is not None else "dictionnaire"
        L.append(f"- Jeu de besoins : `{_relatif(JEUX[jeu].besoins)}/`, {nature} "
                 f"`{_relatif(JEUX[jeu].source)}`")
    L.append(f"- Réponses LLM : {source}")
    L.append(
        "- Modèles ayant répondu : "
        + (", ".join(f"{m} ({n})" for m, n in modeles.most_common()) or "(aucun)")
    )
    jetons = sum((l.jetons for l in lignes), llm.Jetons())
    if jetons:
        L.append(f"- Jetons (déclarés à l'enregistrement) : {jetons.lisible()}")
    if source_champs:
        L.append(f"- Champs du modèle (binding) : `{source_champs}` ({nb_champs} champs)")
    else:
        L.append("- Champs du modèle (binding) : non fournis, binding non vérifié")
    L.append(f"- Rapports générés et traces : `{_relatif(dossier_rapports)}/`")
    L.append(f"- Commande : `{commande}`")
    if non_evalues:
        L.append(f"- **{non_evalues} besoin(s) non évalué(s)** (voir Détails)")
    L.append("")

    if mode == MODE_MESURES:
        L.extend(_tableau_mesures(lignes))
        return _details(L, lignes)

    entete = ("#", "Besoin", "Spec valide", "Binding OK", "Schéma PBIR OK",
              "Tours de correction", "Appels LLM", "Pertinence KPI / dim / visuel", "Temps (s)")
    modification = mode == MODE_MODIFICATION
    if modification:
        entete = (*entete, "Modification appliquée", "Reste inchangé")
    L.append("| " + " | ".join(entete) + " |")
    L.append("|" + "|".join("---" for _ in entete) + "|")
    for l in lignes:
        cellules = [
            f"{l.id:02d}",
            l.nom,
            _cellule_spec(l),
            _oui_non(l.binding_ok),
            _cellule_pbir(l),
            "—" if l.tours_correction is None else str(l.tours_correction),
            str(l.appels_llm),
            _pertinence_txt(l.pertinence),
            f"{l.temps_s:.1f}",
        ]
        if modification:
            cellules += [_oui_non(l.modification_ok), _oui_non(l.reste_ok)]
        L.append("| " + " | ".join(cellules) + " |")
    totaux = _ligne_totaux(lignes)
    if modification:
        totaux += [_total_oui(lignes, "modification_ok"), _total_oui(lignes, "reste_ok")]
    L.append("| " + " | ".join(totaux) + " |")
    L.append("")
    L.append(
        "- *Pertinence* : indice de Jaccard entre la spec obtenue et `spec_attendu` "
        "(KPIs / dimensions / types de visuel). "
        "Total = moyenne sur les besoins évalués, un échec d'extraction compte 0."
    )
    L.append(
        "- *Appels LLM* : requêtes auxquelles un modèle a répondu (ce qui consomme le "
        "quota). Les erreurs 429/503 ne comptent pas."
    )
    L.append(
        "- *Binding* : dimensions de la spec rapprochées des champs du modèle, comme le "
        "fait `generer_rapport`."
    )
    L.append("- *Temps* : durée du mode ; en rejeu, latence LLM enregistrée + traitement local.")
    if modification:
        L.append(
            "- *Modification appliquée* : ce que la demande ajoute est là, ce qu'elle retire "
            "n'y est plus. *Reste inchangé* : les autres visuels et filtres sont intacts et "
            "rien d'autre n'est apparu (titres comparés seulement si la demande porte dessus)."
        )
    L.append("")
    return _details(L, lignes)


def _details(L: list[str], lignes: list[LigneEvaluation]) -> str:
    L.append("## Détails")
    L.append("")
    details = False
    for l in lignes:
        points: list[str] = []
        if l.message:
            points.append(l.message)
        points.extend(l.erreurs)
        points.extend(l.avertissements)
        if l.pbir_detail:
            points.append(f"PBIR : {l.pbir_detail}")
        points.extend(l.notes)
        points.extend(f"pertinence : {e}" for e in l.ecarts)
        if l.incidents:
            points.append("incident(s) API : " + " ; ".join(l.incidents))
        if points:
            details = True
            L.append(f"- **{l.id:02d} {l.nom}**")
            L.extend(f"  - {p}" for p in points)
    if not details:
        L.append("- (aucun écart)")
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _ids(texte: str | None) -> list[int] | None:
    if not texte:
        return None
    try:
        return [int(t) for t in texte.split(",") if t.strip()]
    except ValueError as exc:
        raise ValueError(f"--fixtures attend des ids separes par des virgules : {texte!r}") from exc


def _commande(argv: list[str]) -> str:
    morceaux = [a if " " not in a else f'"{a}"' for a in argv]
    return " ".join(["python scripts/evaluer_agent.py", *morceaux])


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(
        prog="python scripts/evaluer_agent.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--mode", choices=MODES, default="pipeline", help="mode evalue (defaut : pipeline)")
    source = p.add_mutually_exclusive_group()
    source.add_argument(
        "--rejouer", action="store_true",
        help="(defaut) reponses LLM rejouees depuis les enregistrements, aucun appel reseau",
    )
    source.add_argument(
        "--enregistrer", action="store_true",
        help="appeler le vrai LLM pour les prompts sans enregistrement et sauvegarder les reponses",
    )
    p.add_argument("--fixtures", metavar="IDS", help="ids separes par des virgules (defaut : tous)")
    p.add_argument(
        "--jeu", choices=tuple(JEUX), default=JEU_DEFAUT,
        help="jeu de besoins des modes pipeline, correction et agent : telco (defaut, une "
        "table), telecomchurn (plusieurs tables, dictionnaire JSON) , telecomchurn-modele "
        "(memes besoins, modele Power BI lu directement) ou telco-en (5 besoins Telco en "
        "anglais)",
    )
    p.add_argument(
        "--champs-modele", metavar="SOURCE", default=None,
        help="champs reels du modele pour le binding : .csv (entete), .txt (une ligne par "
        "nom) ou liste separee par des virgules ; '' pour ne pas verifier le binding "
        "(defaut : ceux du jeu, tests/fixtures/champs_modele_telco.txt pour telco)",
    )
    p.add_argument(
        "--max-appels-reels", type=int, default=PLAFOND_APPELS_REELS, metavar="N",
        help="plafond d'appels reels pour toute l'execution, avec --enregistrer "
        "(defaut : %(default)s)",
    )
    p.add_argument(
        "--enregistrements", metavar="DOSSIER", default=str(DOSSIER_ENREGISTREMENTS),
        help="dossier des enregistrements (defaut : tests/enregistrements)",
    )
    p.add_argument("--sortie", metavar="DOSSIER", default=str(RACINE / "out"),
                   help="dossier du tableau et des rapports (defaut : out/)")
    args = p.parse_args(argv)

    if args.mode not in MODES_DISPONIBLES:
        print(f"Mode {args.mode!r} pas encore disponible ({PHASE_DES_MODES.get(args.mode, "inconnu")}).",
              file=sys.stderr)
        return 2
    if args.jeu != JEU_DEFAUT and args.mode in (MODE_MODIFICATION, MODE_MESURES):
        p.error(f"--jeu concerne les modes pipeline, correction et agent (le mode "
                f"{args.mode} a ses propres cas)")
    jeu = JEUX[args.jeu]
    try:
        fixtures = charger_fixtures(args.mode, _ids(args.fixtures), args.jeu)
    except ValueError as exc:
        p.error(str(exc))

    source_champs = str(jeu.source if jeu.modele else (jeu.champs or "")) \
        if args.champs_modele is None else args.champs_modele
    champs: list[str] | None = None
    if args.champs_modele is None and jeu.modele is not None:
        champs = champs_du_jeu(jeu)
    elif source_champs:
        src = Path(source_champs)
        if src.suffix.lower() in {".csv", ".txt", ".list"} and not src.exists():
            p.error(f"--champs-modele : fichier introuvable : {source_champs}")
        champs = champs_depuis_source(source_champs) or None

    jour = date.today().isoformat()
    sortie = Path(args.sortie)
    suffixe = "" if args.jeu == JEU_DEFAUT else f"_{args.jeu}"
    dossier_rapports = sortie / f"evaluation_{args.mode}{suffixe}_{jour}"
    dossier_enregistrements = Path(args.enregistrements)
    if jeu.sous_dossier and args.mode not in (MODE_MODIFICATION, MODE_MESURES):
        dossier_enregistrements = dossier_enregistrements / jeu.sous_dossier
    print(f"Mode {args.mode} sur {len(fixtures)} besoin(s) — "
          + ("ENREGISTREMENT : appels réels au LLM pour les prompts sans réponse "
             f"(au plus {args.max_appels_reels})" if args.enregistrer
             else "rejeu, aucun appel réseau"))

    try:
        lignes = evaluer(
            fixtures,
            mode=args.mode,
            enregistrer=args.enregistrer,
            dico=dico_du_jeu(jeu),
            champs=champs,
            dossier_enregistrements=dossier_enregistrements,
            dossier_rapports=dossier_rapports,
            valideur_pbir=valideur_pbir_microsoft(),
            plafond_appels_reels=args.max_appels_reels,
        )
    except (ValueError, CleDetectee) as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2

    tableau = sortie / f"evaluation_{args.mode}{suffixe}_{jour}.md"
    tableau.parent.mkdir(parents=True, exist_ok=True)
    tableau.write_text(
        rendre_markdown(
            lignes, mode=args.mode, enregistrer=args.enregistrer, jour=jour,
            commande=_commande(argv),
            source_champs=_relatif(Path(source_champs)) if champs else None,
            nb_champs=len(champs or []),
            dossier_rapports=dossier_rapports,
            dossier_enregistrements=dossier_enregistrements,
            jeu=args.jeu,
        ),
        encoding="utf-8",
    )
    faites = evaluees(lignes)
    if args.mode == MODE_MESURES:
        print(f"\nAttendu : {_total_oui(lignes, 'mesures_attendu_ok')}"
              f" — appels LLM : {sum(l.appels_llm for l in lignes)}"
              f" (dont réels : {sum(l.appels_reels for l in lignes)})")
        print(f"Tableau : {tableau}")
        return 0 if len(faites) == len(lignes) else 1
    print(f"\nSpecs valides : {sum(1 for l in faites if l.spec_valide)}/{len(faites)}"
          f" — appels LLM : {sum(l.appels_llm for l in lignes)}"
          f" (dont réels : {sum(l.appels_reels for l in lignes)})")
    print(f"Tableau : {tableau}")
    return 0 if len(faites) == len(lignes) else 1


if __name__ == "__main__":
    # sortie en francais accentue : UTF-8 meme sur une console cp1252
    for _flux in (sys.stdout, sys.stderr):
        try:
            _flux.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):  # pragma: no cover
            pass
    raise SystemExit(main())
