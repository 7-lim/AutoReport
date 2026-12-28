"""Orchestrateur : enchaine Analyste, Concepteur et Critique, tient l'etat et les limites.

    Analyste (un appel LLM ; questions ou hypotheses)
    -> Concepteur (LLM + outils) -> Critique (controles deterministes,
       puis une seule revue LLM quand ils passent)
        -> correctifs ? le Concepteur reprend la meme conversation avec eux
    Arret : la Critique ne trouve plus rien, 3 boucles, budget d'appels epuise,
    ou spec inchangee apres correctifs.
    -> (option `mesures`) agent des mesures : DAX propose pour les notions du besoin
       absentes du dictionnaire, budget separe, jamais utilise par le rapport.

Toutes les requetes passent par la couche LLM commune (repli entre fournisseurs,
quota, budget AUTOREPORT_MAX_APPELS partage par toute l'execution).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from agents import analyste, concepteur, mesures as agent_mesures
from agents.critique import ResultatCritique, ValideurPbir, critiquer, problemes_connus, revue_llm
from agents.etat import BoucleCritique, EtatAgent
from agents.outils import MAX_VISUELS, resume_brouillon
from nlu import llm
from nlu.config import Settings, load_settings
from nlu.correction import decrire_changements
from nlu.dictionary import DataDictionary, load_dictionary
from nlu.extractor import ExtractionError, verifier_cle
from nlu.schema import RapportSpec

AGENT = "orchestrateur"
MAX_BOUCLES_DEFAUT = 3
#: mode modification : visuels ajoutables au-dela de ceux du rapport de depart
MARGE_VISUELS = 2
#: appels restants requis pour la revue LLM : la revue, puis une boucle de correction
APPELS_REVUE = 2

ARRET_SUCCES = "succes"
ARRET_MAX_BOUCLES = "max_boucles"
ARRET_BUDGET = "budget"
ARRET_STAGNATION = "spec_inchangee"
ARRET_ECHEC_LLM = "echec_llm"

_LIBELLES_ARRET = {
    ARRET_SUCCES: "succes",
    ARRET_MAX_BOUCLES: "nombre maximal de boucles atteint",
    ARRET_BUDGET: "budget d'appels LLM epuise",
    ARRET_STAGNATION: "spec inchangee apres les correctifs",
    ARRET_ECHEC_LLM: "appel LLM impossible",
}


class AgentError(ExtractionError):
    """Le Concepteur n'a produit aucune spec (premier run en echec)."""


@dataclass
class ResultatAgent:
    spec: RapportSpec
    etat: EtatAgent
    critique: ResultatCritique
    arret: str
    max_boucles: int
    appels: int
    max_appels: int | None
    erreur_llm: str | None = None
    jetons: llm.Jetons = field(default_factory=llm.Jetons)
    #: appels hors boucles Concepteur -> Critique : (etape, modele)
    autres_appels: list[tuple[str, str]] = field(default_factory=list)
    #: agent des mesures (option `mesures`), budget a part
    mesures: agent_mesures.ResultatMesures | None = None

    @property
    def ok(self) -> bool:
        return self.arret == ARRET_SUCCES

    @property
    def boucles(self) -> int:
        return len(self.etat.boucles)

    @property
    def tours_correction(self) -> int:
        """Boucles de correction apres la premiere conception."""
        return max(0, self.boucles - 1)

    def message_echec(self) -> str:
        if self.ok:
            return ""
        lignes = [
            f"Agent arrete apres {self.boucles} boucle(s) : "
            f"{_LIBELLES_ARRET.get(self.arret, self.arret)}."
        ]
        if self.erreur_llm:
            lignes.append(f"Erreur LLM : {self.erreur_llm.splitlines()[0]}")
        if self.critique.correctifs:
            lignes.append("Correctifs restants :")
            lignes.extend(f"- {c}" for c in self.critique.correctifs)
        return "\n".join(lignes)


def retour_critique(correctifs: list[str], etat: EtatAgent, *, modification: bool = False) -> str:
    """Message du Critique au Concepteur : correctifs concrets + brouillon actuel."""
    lignes = "\n".join(f"- {c}" for c in correctifs)
    outils_cites = (
        concepteur.OUTILS_MODIFICATION if modification
        else "retirer_visuel, ajouter_visuel, ajouter_cartes_kpi, ajouter_filtre, retirer_filtre"
    )
    return (
        "RETOUR DU CRITIQUE : le rapport doit etre corrige.\n"
        f"{lignes}\n\n"
        "BROUILLON ACTUEL :\n"
        f"{resume_brouillon(etat)}\n\n"
        f"Corrige avec les outils ({outils_cites}), puis appelle terminer(titre, reformulation)."
    )


def orchestrer(
    besoin: str,
    *,
    dico: DataDictionary | None = None,
    champs_reels: list[str] | None = None,
    settings: Settings | None = None,
    session: llm.SessionLLM | None = None,
    max_boucles: int = MAX_BOUCLES_DEFAUT,
    valideur_pbir: ValideurPbir | None = None,
    analyser: bool = True,
    demander: analyste.Demander | None = None,
    revue: bool = True,
    spec_depart: RapportSpec | None = None,
    mesures: bool = False,
    valideur_dax: agent_mesures.ValideurDax | None = None,
) -> ResultatAgent:
    """Execute l'agent sur un besoin. Leve AgentError si aucune spec n'est produite.

    `analyser` : passe d'abord par l'Analyste (un appel LLM). `demander` : pose ses
    questions a l'utilisateur ; sans lui, chaque ambiguite devient une hypothese.
    `revue` : une revue LLM du Critique quand les controles deterministes passent
    (une fois, s'il reste de quoi appliquer ses correctifs).
    `spec_depart` : mode modification. `besoin` est alors la modification demandee ;
    le brouillon part de ce rapport, le Concepteur a l'outil `modifier_visuel` et le
    Critique ne renvoie que les problemes absents du rapport de depart. L'appelant
    coupe en general l'Analyste et la revue LLM (`analyser`, `revue`).
    `mesures` : a la fin, l'agent des mesures propose le DAX des notions absentes du
    dictionnaire (budget AUTOREPORT_MAX_APPELS_MESURES a part) ; `valideur_dax` les
    valide sur le modele (serveur MCP Power BI Modeling).
    """
    if not besoin or not besoin.strip():
        raise AgentError("Description metier vide.")
    settings = settings or load_settings()
    dico = dico or load_dictionary()
    verifier_cle(settings)
    session = session if session is not None else llm.SessionLLM(max_appels=settings.max_appels)
    max_boucles = max(1, max_boucles)

    modification = spec_depart is not None
    etat = EtatAgent(besoin=besoin.strip())
    connus: set[str] | None = None
    if spec_depart is not None:
        etat = etat.model_copy(update={
            "titre_rapport": spec_depart.titre_rapport,
            "reformulation": spec_depart.reformulation,
            "visualisations": list(spec_depart.visualisations),
            "filtres": list(spec_depart.filtres),
            "limite_visuels": max(MAX_VISUELS, len(spec_depart.visualisations) + MARGE_VISUELS),
        })
        connus = problemes_connus(spec_depart, dico, champs_reels=champs_reels)
        etat.noter(AGENT, "rapport de depart",
                   f"{len(spec_depart.visualisations)} visuel(s), {len(spec_depart.filtres)} "
                   f"filtre(s) ; {len(connus)} probleme(s) deja present(s), non renvoye(s)")
    etapes = "analyste, puis concepteur et critique" if analyser else "concepteur puis critique"
    if modification:
        etapes = f"modification : {etapes}"
    if mesures:
        etapes += ", puis agent des mesures"
    etat.noter(AGENT, "plan", f"{etapes}, {max_boucles} boucle(s) au plus, "
                              f"budget {session.max_appels or 'illimite'} appel(s)")
    autres_appels: list[tuple[str, str]] = []
    if analyser:
        modele = _analyser(etat, dico, settings, session, demander)
        if modele:
            autres_appels.append(("analyste", modele))
    agent = concepteur.creer_concepteur(modification)
    if spec_depart is not None:
        prompt = concepteur.prompt_modification(besoin, spec_depart)
    else:
        prompt = concepteur.prompt_initial(besoin, analyste.texte_pour_concepteur(etat, dico))
    messages: list | None = None
    critique: ResultatCritique | None = None
    arret = ARRET_MAX_BOUCLES
    erreur_llm: str | None = None
    spec_precedente: RapportSpec | None = None
    revue_faite = not revue

    for numero in range(1, max_boucles + 1):
        depart = etat.model_copy(deep=True)
        trace_appel: dict = {}
        try:
            run = llm.executer_agent(
                agent,
                prompt,
                nouvelles_deps=lambda: concepteur.ContexteConcepteur(
                    etat=depart.model_copy(deep=True), dico=dico
                ),
                message_history=messages,
                settings=settings,
                session=session,
                trace=trace_appel,
            )
        except llm.AppelLLMError as exc:
            for incident in trace_appel.get("incidents", []):
                etat.noter(AGENT, "incident", incident)
            if etat.spec is None:
                raise AgentError(f"Agent impossible : {exc}") from exc
            arret = ARRET_BUDGET if isinstance(exc, llm.BudgetLLMEpuise) else ARRET_ECHEC_LLM
            erreur_llm = str(exc)
            break  # l'arret est note apres la boucle

        etat = run.deps.etat
        messages = run.messages
        for incident in trace_appel.get("incidents", []):
            etat.noter(AGENT, "incident", incident)
        spec: RapportSpec = run.sortie
        boucle = BoucleCritique(numero=numero, modele=run.modele, appels=run.appels)
        if spec_precedente is not None:
            boucle.changements = decrire_changements(spec_precedente, spec)

        critique = critiquer(spec, dico, champs_reels=champs_reels, valideur_pbir=valideur_pbir,
                             analyse=etat.analyse, connus=connus)
        bilan = "ok" if critique.ok else f"{len(critique.correctifs)} correctif(s)"
        if critique.anciens:
            bilan += f" ; {len(critique.anciens)} probleme(s) deja present(s) ignore(s)"
        etat.noter("critique", " + ".join(critique.controles), bilan)
        if critique.ok and not revue_faite:
            revue_faite = True
            reste = _appels_restants(session)
            if numero >= max_boucles:
                etat.noter("critique", "revue_llm", "non faite : derniere boucle")
            elif reste < APPELS_REVUE:
                etat.noter("critique", "revue_llm",
                           f"non faite : {reste} appel(s) restant(s), {APPELS_REVUE} requis")
            else:
                modele = _revue(etat, spec, dico, settings, session, critique)
                if modele:
                    autres_appels.append(("revue", modele))
        boucle.correctifs = list(critique.correctifs)
        boucle.origines = list(critique.origines)
        etat.boucles.append(boucle)

        if critique.ok:
            arret = ARRET_SUCCES
            break
        if spec_precedente is not None and spec == spec_precedente:
            arret = ARRET_STAGNATION
            break
        spec_precedente = spec
        if numero < max_boucles:
            prompt = retour_critique(critique.correctifs, etat, modification=modification)
            etat.noter(AGENT, "renvoi au concepteur", f"{len(critique.correctifs)} correctif(s)")

    if arret != ARRET_SUCCES:
        etat.noter(AGENT, "arret", _LIBELLES_ARRET[arret])
    assert etat.spec is not None and critique is not None
    res_mesures = None
    if mesures:
        # budget a part ; les modeles hors quota ne sont pas resollicites
        session_mesures = llm.SessionLLM(max_appels=settings.max_appels_mesures,
                                         hors_quota=set(session.hors_quota))
        res_mesures = agent_mesures.proposer_mesures(
            etat.besoin, dico, spec=etat.spec, settings=settings, session=session_mesures,
            valideur=valideur_dax,
        )
        for etape, bilan in res_mesures.evenements:
            etat.noter(agent_mesures.AGENT, etape, bilan)
    return ResultatAgent(
        spec=etat.spec,
        etat=etat,
        critique=critique,
        arret=arret,
        max_boucles=max_boucles,
        appels=session.appels,
        max_appels=session.max_appels,
        jetons=session.jetons,
        erreur_llm=erreur_llm,
        autres_appels=autres_appels,
        mesures=res_mesures,
    )


def _appels_restants(session: llm.SessionLLM) -> float:
    if not session.max_appels:
        return float("inf")
    return session.max_appels - session.appels


def _nom_modele(trace_appel: dict) -> str | None:
    if not trace_appel.get("modele"):
        return None
    return f"{trace_appel.get('fournisseur')}:{trace_appel['modele']}"


def _revue(
    etat: EtatAgent,
    spec: RapportSpec,
    dico: DataDictionary,
    settings: Settings,
    session: llm.SessionLLM,
    critique: ResultatCritique,
) -> str | None:
    """Revue LLM du Critique ; ses correctifs rejoignent `critique`. Un echec ne
    bloque pas : la spec a passe les controles deterministes."""
    trace_appel: dict = {}
    try:
        retenus, ecartes = revue_llm(
            spec, dico, besoin=etat.besoin, analyse=analyste.texte_pour_concepteur(etat, dico),
            settings=settings, session=session, trace=trace_appel,
        )
    except llm.AppelLLMError as exc:
        for incident in trace_appel.get("incidents", []):
            etat.noter(AGENT, "incident", incident)
        etat.noter("critique", "revue_llm", f"indisponible ({str(exc).splitlines()[0]})")
        return None
    for incident in trace_appel.get("incidents", []):
        etat.noter(AGENT, "incident", incident)
    critique.controles.append("revue_llm")
    critique.ajouter("revue_llm", retenus)
    etat.noter("critique", "revue_llm",
               "ok, rien a corriger" if not retenus else f"{len(retenus)} correctif(s)")
    if ecartes:
        etat.noter("critique", "revue_llm ecartes",
                   f"{len(ecartes)} correctif(s) hors dictionnaire ou en trop")
    return _nom_modele(trace_appel)


def _analyser(
    etat: EtatAgent,
    dico: DataDictionary,
    settings: Settings,
    session: llm.SessionLLM,
    demander: analyste.Demander | None,
) -> str | None:
    """Etape de l'Analyste. Un echec n'arrete pas l'execution : le Concepteur
    travaille alors sur le besoin seul. Renvoie le modele qui a repondu."""
    trace_appel: dict = {}
    try:
        res = analyste.analyser(etat.besoin, dico, settings=settings, session=session,
                                trace=trace_appel)
    except llm.AppelLLMError as exc:
        for incident in trace_appel.get("incidents", []):
            etat.noter(AGENT, "incident", incident)
        etat.noter(analyste.AGENT, "analyser_besoin",
                   f"indisponible ({str(exc).splitlines()[0]}) : le concepteur part du besoin seul")
        return None
    for incident in trace_appel.get("incidents", []):
        etat.noter(AGENT, "incident", incident)
    etat.analyse = res.analyse
    a = res.analyse
    etat.noter(analyste.AGENT, "analyser_besoin",
               f"mesures : {', '.join(a.mesures) or '(aucune)'} ; axes : "
               f"{', '.join(a.axes) or '(aucun)'} ; {len(a.ambiguites)} ambiguite(s)")
    if res.ecartees:
        etat.noter(analyste.AGENT, "cles ecartees",
                   f"absentes du dictionnaire : {', '.join(res.ecartees)}")
    if res.retirees:
        etat.noter(analyste.AGENT, "mesures retirees", "; ".join(res.retirees))
    if res.ajoutees:
        etat.noter(analyste.AGENT, "mesures ajoutees", "; ".join(res.ajoutees))
    if res.axes_retires:
        etat.noter(analyste.AGENT, "axes retires", "; ".join(res.axes_retires))
    analyste.resoudre_ambiguites(etat, dico, demander)
    return _nom_modele(trace_appel)


# --------------------------------------------------------------------------- #
# Trace lisible (<Nom>.trace.md)
# --------------------------------------------------------------------------- #
def rendre_entete_agent(resultat: ResultatAgent) -> list[str]:
    """Sections "Hypotheses" et "Questions / reponses" (si renseignees), placees en
    tete de la trace : ce que le relecteur doit valider d'abord."""
    etat = resultat.etat
    L: list[str] = []
    if etat.hypotheses:
        L.append("## Hypothèses")
        L.extend(f"- {h}" for h in etat.hypotheses)
        L.append("")
    if etat.questions_reponses:
        L.append("## Questions / réponses")
        L.extend(f"- Q : {q}\n  R : {r}" for q, r in etat.questions_reponses)
        L.append("")
    return L


def rendre_trace_agent(resultat: ResultatAgent, *, fichier_mesures: str | None = None) -> list[str]:
    """Sections "Etapes de l'agent", "Boucles de correction", "Mesures proposees"
    (option `mesures`) et "Budget"."""
    etat = resultat.etat
    L: list[str] = []
    L.append("## Étapes de l'agent")
    for i, e in enumerate(etat.evenements, start=1):
        L.append(f"{i}. {e.agent} · {e.outil} → {e.resultat}")
    L.append("")

    L.append("## Boucles de correction")
    L.append(
        f"- Boucles : {resultat.boucles} / {resultat.max_boucles} au plus  —  "
        f"arret : {_LIBELLES_ARRET.get(resultat.arret, resultat.arret)}"
    )
    for b in etat.boucles:
        modele = f" ({llm.modele_lisible(b.modele)}, {b.appels} appel(s))" if b.modele else ""
        etat_critique = (
            "critique ok" if not b.correctifs else f"{len(b.correctifs)} correctif(s)"
        )
        L.append(f"- Boucle {b.numero}{modele} : {etat_critique}")
        for c in b.changements:
            L.append(f"    - change : {c}")
        for c, origine in zip(b.correctifs, b.origines or [""] * len(b.correctifs)):
            L.append(f"    - correctif ({origine}) : {c}" if origine else f"    - correctif : {c}")
    if resultat.erreur_llm:
        L.append(f"- Erreur LLM : {resultat.erreur_llm.splitlines()[0]}")
    L.append("")

    m = resultat.mesures
    if m is not None:
        L.extend(agent_mesures.rendre_section_trace(m, fichier_mesures))

    L.append("## Budget")
    limite = f" / {resultat.max_appels}" if resultat.max_appels else ""
    L.append(f"- Appels LLM : {resultat.appels}{limite}")
    if resultat.jetons:
        L.append(f"- Jetons : {resultat.jetons.lisible()}")
    modeles = Counter(b.modele for b in etat.boucles if b.modele)
    parties = [f"{llm.modele_lisible(m)} x{n} boucle(s)" for m, n in modeles.items()]
    parties += [f"{etape} : {llm.modele_lisible(nom)}" for etape, nom in resultat.autres_appels]
    if m is not None:
        limite_m = f" / {m.max_appels}" if m.max_appels else ""
        L.append(f"- Agent des mesures : {m.appels}{limite_m} appel(s), budget a part")
        parties += [f"mesures : {llm.modele_lisible(nom)}" for nom in m.modeles]
    if parties:
        L.append("- Modeles : " + ", ".join(parties))
    L.append("")
    return L
