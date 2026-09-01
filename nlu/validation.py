"""Garde-fou : validation d'une RapportSpec contre le dictionnaire de donnees.

Deux niveaux de probleme :
- "erreur"       : la spec reference un champ/mesure inexistant -> spec invalide,
                   on ne genere pas de rapport.
- "avertissement": incoherence de mise en forme (visuel sans axe, mesure absente
                   de kpis, valeur de filtre inconnue...) -> corrigeable, non bloquant.

`completer_spec` recolle les evidences (mesures/dimensions des visuels absentes des
listes kpis/dimensions) avant validation, pour eviter des avertissements inutiles.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nlu.dictionary import DataDictionary, normaliser
from nlu.schema import Operateur, RapportSpec, TypeVisuel, Visualisation

NIVEAU_ERREUR = "erreur"
NIVEAU_AVERTISSEMENT = "avertissement"

_VISUELS_AVEC_AXE = {TypeVisuel.BAR_CHART.value, TypeVisuel.LINE_CHART.value}


def _val(x) -> str:
    """Valeur d'un enum Pydantic (str) qu'il soit stocke en Enum ou en str."""
    return x.value if hasattr(x, "value") else str(x)


@dataclass(frozen=True)
class ProblemeValidation:
    niveau: str
    chemin: str
    message: str

    def __str__(self) -> str:  # pragma: no cover - confort d'affichage
        return f"[{self.niveau}] {self.chemin} : {self.message}"


@dataclass
class ResultatValidation:
    spec: RapportSpec
    problemes: list[ProblemeValidation] = field(default_factory=list)

    @property
    def erreurs(self) -> list[ProblemeValidation]:
        return [p for p in self.problemes if p.niveau == NIVEAU_ERREUR]

    @property
    def avertissements(self) -> list[ProblemeValidation]:
        return [p for p in self.problemes if p.niveau == NIVEAU_AVERTISSEMENT]

    @property
    def ok(self) -> bool:
        return not self.erreurs


def completer_spec(spec: RapportSpec) -> RapportSpec:
    """Renvoie une copie ou kpis/dimensions incluent tout ce qui apparait dans les visuels."""
    kpis = list(dict.fromkeys(spec.kpis))
    dims = list(dict.fromkeys(spec.dimensions))

    for v in spec.visualisations:
        for m in v.mesures:
            if m not in kpis:
                kpis.append(m)
        for champ in (v.axe, v.legende):
            if champ and champ not in dims:
                dims.append(champ)
    for f in spec.filtres:
        if f.champ and f.champ not in dims:
            dims.append(f.champ)

    return spec.model_copy(update={"kpis": kpis, "dimensions": dims})


def _valider_visuel(
    idx: int, v: Visualisation, dico: DataDictionary, spec: RapportSpec
) -> list[ProblemeValidation]:
    p: list[ProblemeValidation] = []
    base = f"visualisations[{idx}]"
    vtype = _val(v.type)

    for j, m in enumerate(v.mesures):
        if dico.get_mesure(m) is None:
            p.append(ProblemeValidation(NIVEAU_ERREUR, f"{base}.mesures[{j}]",
                                        f"mesure inconnue du dictionnaire : {m!r}"))
        elif m not in spec.kpis:
            p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.mesures[{j}]",
                                        f"mesure {m!r} absente de la liste 'kpis'"))

    for nom_champ, valeur in (("axe", v.axe), ("legende", v.legende)):
        if valeur is None:
            continue
        if dico.get_dimension(valeur) is None:
            p.append(ProblemeValidation(NIVEAU_ERREUR, f"{base}.{nom_champ}",
                                        f"dimension inconnue du dictionnaire : {valeur!r}"))
        elif valeur not in spec.dimensions:
            p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.{nom_champ}",
                                        f"dimension {valeur!r} absente de la liste 'dimensions'"))

    if not v.mesures:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.mesures",
                                    "aucune mesure sur le visuel"))

    if vtype in _VISUELS_AVEC_AXE and not v.axe:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.axe",
                                    f"un visuel {vtype} devrait avoir un axe"))
    if vtype == TypeVisuel.CARTE_KPI.value and v.axe:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.axe",
                                    "une carte_kpi ne devrait pas avoir d'axe"))
    if vtype == TypeVisuel.CARTE_KPI.value and len(v.mesures) > 1:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.mesures",
                                    "une carte_kpi ne devrait porter qu'une seule mesure"))
    return p


def _valider_filtre(idx: int, f, dico: DataDictionary) -> list[ProblemeValidation]:
    p: list[ProblemeValidation] = []
    base = f"filtres[{idx}]"
    dim = dico.get_dimension(f.champ)
    if dim is None:
        p.append(ProblemeValidation(NIVEAU_ERREUR, f"{base}.champ",
                                    f"dimension inconnue du dictionnaire : {f.champ!r}"))
        return p

    op = _val(f.operateur)
    n = len(f.valeurs)
    if op in {Operateur.EGAL.value, Operateur.DIFFERENT.value} and n != 1:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.valeurs",
                                    f"l'operateur {op!r} attend 1 valeur, {n} fournie(s)"))
    if op == Operateur.ENTRE.value and n != 2:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.valeurs",
                                    f"l'operateur 'entre' attend 2 valeurs, {n} fournie(s)"))
    if op == Operateur.DANS.value and n == 0:
        p.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, f"{base}.valeurs",
                                    "l'operateur 'dans' attend au moins 1 valeur"))

    connues = dim.valeurs_connues()
    if connues:
        for k, val in enumerate(f.valeurs):
            if normaliser(val) not in connues:
                attendues = ", ".join(v.libelle for v in dim.valeurs)
                p.append(ProblemeValidation(
                    NIVEAU_AVERTISSEMENT, f"{base}.valeurs[{k}]",
                    f"valeur {val!r} hors des valeurs connues de {f.champ!r} ({attendues})"))
    return p


def valider_spec(spec: RapportSpec, dico: DataDictionary) -> ResultatValidation:
    """Valide une spec contre le dictionnaire. Ne modifie pas `spec`."""
    problemes: list[ProblemeValidation] = []

    for i, cle in enumerate(spec.kpis):
        if dico.get_mesure(cle) is None:
            problemes.append(ProblemeValidation(NIVEAU_ERREUR, f"kpis[{i}]",
                                                f"mesure inconnue du dictionnaire : {cle!r}"))
    for i, champ in enumerate(spec.dimensions):
        if dico.get_dimension(champ) is None:
            problemes.append(ProblemeValidation(NIVEAU_ERREUR, f"dimensions[{i}]",
                                                f"dimension inconnue du dictionnaire : {champ!r}"))

    for i, f in enumerate(spec.filtres):
        problemes.extend(_valider_filtre(i, f, dico))

    if not spec.visualisations:
        problemes.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, "visualisations",
                                            "aucune visualisation proposee"))
    for i, v in enumerate(spec.visualisations):
        problemes.extend(_valider_visuel(i, v, dico, spec))

    if not spec.titre_rapport.strip():
        problemes.append(ProblemeValidation(NIVEAU_AVERTISSEMENT, "titre_rapport",
                                            "titre de rapport vide"))

    return ResultatValidation(spec=spec, problemes=problemes)
