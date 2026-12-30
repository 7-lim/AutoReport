"""Agent Concepteur : construit la RapportSpec outil par outil.

Il cherche les notions du besoin dans le dictionnaire (index compact dans ses
instructions, details par `rechercher_dictionnaire`), puis ajoute titre, visuels et
filtres avec des outils qui verifient chaque cle. L'outil final `terminer` assemble
la spec en Python : le LLM n'ecrit jamais le JSON de la spec.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from nlu import llm  # noqa: F401 - avant pydantic_ai : ni banniere ni verification reseau
from pydantic_ai import Agent, ModelRetry, RunContext, ToolOutput

from agents import outils
from agents.etat import EtatAgent
from nlu.dictionary import DataDictionary
from nlu.langue import consigne_langue
from nlu.prompt import REGLE_CHOIX_VISUELS, REGLE_FILTRES, ROLE
from nlu.schema import Operateur, RapportSpec, TypeVisuel

AGENT = "concepteur"

#: reessais par outil mal appele (et pour `terminer` refuse)
REESSAIS = 2

METHODE = """\
METHODE (outils) - chaque appel d'outil coute un appel au LLM et le budget est bas.
1. Repere les notions du besoin : mesures, axes d'analyse, restrictions de population.
   Compte aussi les mesures implicites : parler des clients eux-memes ("repartition des
   clients", "suivi des clients") demande le nombre de clients ; une notion large
   (fidelite, adoption...) peut demander plusieurs mesures.
   Si la cle d'une notion n'est pas evidente dans l'INDEX, appelle rechercher_dictionnaire
   et utilise la mesure trouvee.
2. Ajoute les graphiques : si le besoin a un axe d'analyse ("par", "selon", "entre",
   "versus", "evolution"), ajouter_visuel pour chaque mesure reperee, chacune dans son
   graphique sur cet axe, et AUCUNE carte KPI. Sans axe d'analyse (vue d'ensemble,
   chiffres cles), ajouter_cartes_kpi pour toutes les cartes en un seul appel.
   ajouter_filtre si le besoin restreint la population (valeurs : valeurs_dimension).
3. Si un outil repond ERREUR, corrige-toi avec l'appel suivant.
   Si le type de visuel ou une notion metier reste incertain, charger_skill(nom) pour
   le detail d'un SKILL DISPONIBLE ; seulement en cas de doute (un appel de plus).
4. Quand chaque mesure reperee a son visuel, appelle terminer(titre, reformulation).
   N'appelle retirer_visuel que pour corriger une ERREUR ou un RETOUR DU CRITIQUE.
"""

#: regle d'economie de l'agent : celle du Critique (cartes KPI non comptees). Celle du
#: pipeline (nlu/prompt.py) reste inchangee pour ne pas invalider ses enregistrements.
REGLE_ECONOMIE_AGENT = f"""\
1 a 3 graphiques ou tables, une seule idee par visuel, et
   AUCUN doublon - deux visuels ne doivent pas montrer le meme couple (mesure, dimension).
   Les cartes KPI ne comptent pas dans ces 3 : une carte par mesure, seulement si le
   besoin demande des valeurs globales sans axe d'analyse (vue d'ensemble, chiffres cles).
   {outils.MAX_VISUELS} visuels au plus en tout. En cas de doute, produis moins de visuels.
"""

REGLES = (
    """\
REGLES STRICTES
1. N'utilise QUE les cles de l'INDEX ci-dessous (mesures : cle ; dimensions : champ).
   N'invente jamais une cle. Si une notion du besoin n'existe pas dans le dictionnaire,
   choisis l'element existant le plus proche, ou ignore la notion.
2. Tous les textes visibles (titre, reformulation, titres de visuels) sont en FRANCAIS.
3. Choix des visuels :
"""
    + REGLE_CHOIX_VISUELS
    + "4. Economie de visuels : "
    + REGLE_ECONOMIE_AGENT
    + "5. "
    + REGLE_FILTRES
)


def instructions(dico: DataDictionary) -> str:
    return (
        f"{ROLE}\n{METHODE}\n{REGLES}\n"
        "SKILLS DISPONIBLES (detail : charger_skill) :\n"
        f"{outils.liste_skills(outils.skills_concepteur())}\n\n"
        "INDEX DU DICTIONNAIRE (source de verite) :\n"
        f"{outils.index_compact(dico)}\n"
    )


def prompt_initial(besoin: str, analyse: str = "") -> str:
    """Premier message : le besoin, puis l'analyse de l'Analyste s'il y en a une."""
    texte = f'{consigne_langue(besoin)}BESOIN METIER A ANALYSER :\n"""{besoin.strip()}"""'
    return f"{texte}\n\n{analyse}" if analyse else texte


#: outils de modification cites dans les messages du mode modification
OUTILS_MODIFICATION = ("modifier_visuel, retirer_visuel, ajouter_visuel, ajouter_cartes_kpi, "
                       "ajouter_filtre, retirer_filtre")


def prompt_modification(demande: str, spec: RapportSpec) -> str:
    """Premier message du mode modification : le rapport actuel (deja dans le
    brouillon), puis la modification demandee."""
    return (
        # la langue suit le rapport existant, pas la demande de modification
        f"{consigne_langue(f'{spec.titre_rapport}. {spec.reformulation}')}"
        "MODIFICATION D'UN RAPPORT EXISTANT. Le brouillon contient deja ce rapport :\n"
        f"{outils.resume_spec(spec)}\n"
        f"reformulation : {spec.reformulation!r}\n\n"
        f'MODIFICATION DEMANDEE :\n"""{demande.strip()}"""\n\n'
        "Applique SEULEMENT cette modification, avec les outils "
        f"({OUTILS_MODIFICATION}) ; modifier_visuel change un visuel en gardant sa place. "
        "Ne touche pas au reste du rapport. Puis appelle terminer avec le titre actuel "
        "(ou le nouveau, si la demande le change) et la reformulation actuelle."
    )


@dataclass
class ContexteConcepteur:
    """Dependances des outils : l'etat a modifier et le dictionnaire."""

    etat: EtatAgent
    dico: DataDictionary


def _court(texte: str, n: int = 140) -> str:
    texte = " ".join(texte.split())
    return texte if len(texte) <= n else texte[: n - 1] + "…"


@lru_cache(maxsize=2)
def creer_concepteur(modification: bool = False) -> Any:
    """Agent Pydantic AI du Concepteur (sans modele : la couche LLM le fournit).

    `modification` : ajoute l'outil `modifier_visuel` (mode modification). Le
    Concepteur de creation garde exactement ses outils : leurs definitions font
    partie de l'empreinte des enregistrements."""
    agent = Agent(
        deps_type=ContexteConcepteur,
        retries=REESSAIS,
        # tous les outils d'une reponse s'executent, `terminer` en dernier : le
        # LLM peut ajouter ses visuels et terminer dans la meme reponse
        # (outils `sequential` : ils modifient l'etat partage, l'ordre des visuels
        # doit suivre l'ordre des appels)
        end_strategy="exhaustive",
        output_type=ToolOutput(_terminer, name="terminer"),
    )

    @agent.instructions
    def _instructions(ctx: RunContext[ContexteConcepteur]) -> str:
        return instructions(ctx.deps.dico)

    @agent.tool(sequential=True)
    def rechercher_dictionnaire(ctx: RunContext[ContexteConcepteur], requete: str) -> list[dict]:
        """Cherche dans le dictionnaire les mesures et dimensions proches d'une notion du besoin.

        Args:
            requete: notion en francais, par exemple "taux de resiliation" ou "type de contrat".
        """
        resultats = outils.rechercher_dictionnaire(ctx.deps.dico, requete)
        cles = [r.get("cle") or r.get("champ") for r in resultats]
        ctx.deps.etat.noter(AGENT, f"rechercher_dictionnaire({requete!r})",
                            ", ".join(cles) or "aucun resultat")
        return resultats

    @agent.tool(sequential=True)
    def charger_skill(ctx: RunContext[ContexteConcepteur], nom: str) -> str:
        """Documentation complete d'un skill (SKILLS DISPONIBLES) : quand l'utiliser,
        roles des champs, pieges, exemples.

        Args:
            nom: nom du skill, par exemple "scatter" ou "choix_visuel".
        """
        texte = outils.charger_skill(nom)
        resultat = texte if texte.startswith("ERREUR") else f"{len(texte)} caracteres"
        ctx.deps.etat.noter(AGENT, f"charger_skill({nom!r})", _court(resultat))
        return texte

    @agent.tool(sequential=True)
    def valeurs_dimension(ctx: RunContext[ContexteConcepteur], champ: str) -> dict | str:
        """Detail d'une dimension : description et valeurs possibles (pour un filtre).

        Args:
            champ: champ de la dimension, tel que dans l'INDEX.
        """
        resultat = outils.valeurs_dimension(ctx.deps.dico, champ)
        apercu = resultat if isinstance(resultat, str) else ", ".join(resultat.get("valeurs", []))
        ctx.deps.etat.noter(AGENT, f"valeurs_dimension({champ!r})", _court(apercu or "ok"))
        return resultat

    @agent.tool(sequential=True)
    def ajouter_cartes_kpi(ctx: RunContext[ContexteConcepteur], mesures: list[str]) -> str:
        """Ajoute une carte KPI par mesure, en un seul appel (titre : libelle de la mesure).

        Seulement pour des valeurs globales, sans axe d'analyse (vue d'ensemble).

        Args:
            mesures: cles de mesures de l'INDEX, une carte par mesure.
        """
        resultat = outils.ajouter_cartes_kpi(ctx.deps.etat, ctx.deps.dico, mesures)
        ctx.deps.etat.noter(AGENT, "ajouter_cartes_kpi", _court(resultat.replace("\n", " ; ")))
        return resultat

    @agent.tool(sequential=True)
    def ajouter_visuel(
        ctx: RunContext[ContexteConcepteur],
        type: TypeVisuel,
        titre: str,
        mesures: list[str],
        axe: str | None = None,
        legende: str | None = None,
    ) -> str:
        """Ajoute un visuel au rapport.

        Args:
            type: type de visuel (regle 3 "Choix des visuels").
            titre: titre affiche, en francais.
            mesures: cles de mesures de l'INDEX (une seule pour une carte_kpi ou un
                donut ; scatter : X puis Y ; combo : colonnes puis courbe ; slicer : aucune).
            axe: champ de dimension en axe (obligatoire sauf carte_kpi et table ;
                lignes d'une matrix).
            legende: champ de dimension secondaire (serie / couleur ; colonnes d'une
                matrix), optionnel.
        """
        resultat = outils.ajouter_visuel(
            ctx.deps.etat, ctx.deps.dico, _valeur(type), titre, mesures, axe, legende
        )
        ctx.deps.etat.noter(AGENT, "ajouter_visuel", _court(resultat))
        return resultat

    @agent.tool(sequential=True)
    def retirer_visuel(ctx: RunContext[ContexteConcepteur], numero: int) -> str:
        """Retire le visuel numero `numero` (1 = le premier).

        Args:
            numero: numero du visuel, tel que donne par ajouter_visuel.
        """
        resultat = outils.retirer_visuel(ctx.deps.etat, numero)
        ctx.deps.etat.noter(AGENT, "retirer_visuel", _court(resultat))
        return resultat

    if modification:
        @agent.tool(sequential=True)
        def modifier_visuel(
            ctx: RunContext[ContexteConcepteur],
            numero: int,
            type: TypeVisuel | None = None,
            titre: str | None = None,
            mesures: list[str] | None = None,
            axe: str | None = None,
            legende: str | None = None,
        ) -> str:
            """Change le visuel numero `numero` en gardant sa place dans le rapport.

            Ne donne que ce qui change : un argument absent garde sa valeur actuelle.

            Args:
                numero: numero du visuel dans le rapport (1 = le premier).
                type: nouveau type de visuel (regle 3 "Choix des visuels").
                titre: nouveau titre affiche, en francais.
                mesures: nouvelles cles de mesures de l'INDEX (remplacent les actuelles).
                axe: nouveau champ de dimension en axe ; "" pour le retirer.
                legende: nouveau champ de dimension en legende ; "" pour la retirer.
            """
            resultat = outils.modifier_visuel(
                ctx.deps.etat, ctx.deps.dico, numero,
                _valeur(type) if type is not None else None, titre, mesures, axe, legende,
            )
            ctx.deps.etat.noter(AGENT, "modifier_visuel", _court(resultat))
            return resultat

    @agent.tool(sequential=True)
    def ajouter_filtre(
        ctx: RunContext[ContexteConcepteur],
        champ: str,
        operateur: Operateur,
        valeurs: list[str],
    ) -> str:
        """Ajoute un filtre qui restreint la population du rapport.

        Args:
            champ: champ de dimension de l'INDEX.
            operateur: egal, different, dans, superieur, inferieur ou entre.
            valeurs: libelles francais des valeurs (voir valeurs_dimension).
        """
        resultat = outils.ajouter_filtre(
            ctx.deps.etat, ctx.deps.dico, champ, _valeur(operateur), valeurs
        )
        ctx.deps.etat.noter(AGENT, "ajouter_filtre", _court(resultat))
        return resultat

    @agent.tool(sequential=True)
    def retirer_filtre(ctx: RunContext[ContexteConcepteur], numero: int) -> str:
        """Retire le filtre numero `numero` (1 = le premier).

        Args:
            numero: numero du filtre, tel que donne par ajouter_filtre.
        """
        resultat = outils.retirer_filtre(ctx.deps.etat, numero)
        ctx.deps.etat.noter(AGENT, "retirer_filtre", _court(resultat))
        return resultat

    return agent


def _valeur(x: Any) -> str:
    return x.value if hasattr(x, "value") else str(x)


def _terminer(ctx: RunContext[ContexteConcepteur], titre: str, reformulation: str = "") -> RapportSpec:
    """Termine le rapport, quand les visuels sont en place.

    Args:
        titre: titre du rapport, en francais.
        reformulation: reformulation du besoin en une phrase, en francais.
    """
    etat: EtatAgent = ctx.deps.etat
    if not etat.visualisations:
        raise ModelRetry("aucun visuel : appelle ajouter_visuel avant terminer")
    if outils.definir_rapport(etat, titre, reformulation or etat.reformulation).startswith("ERREUR"):
        raise ModelRetry("titre vide : donne un titre de rapport a terminer")
    spec = etat.assembler_spec()
    etat.spec = spec
    etat.noter(AGENT, "terminer", f"{len(spec.visualisations)} visuel(s), {len(spec.filtres)} filtre(s)")
    return spec
