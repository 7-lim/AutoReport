"""Generation de la couche rapport PBIR (dossier <Nom>.Report/) a partir d'une
RapportSpec validee.

    from generator import generer_depuis_besoin
    res = generer_depuis_besoin("Taux de resiliation par type de contrat", sortie="out/")
    print(res.dossier, res.trace)

    from generator import modifier_rapport   # mode modification (Phase 6)
    modifier_rapport("out/churn.Report", "transforme le bar chart en line chart")
"""

from generator.errors import GenerationError, GenerationVisuelError
from generator.build import (
    RapportGenere,
    generer_depuis_besoin,
    generer_rapport,
)
from generator.lecture import LectureError, ResultatLecture, lire_rapport
from generator.modification import decrire_modifications, modifier_rapport

__all__ = [
    "GenerationError",
    "GenerationVisuelError",
    "LectureError",
    "RapportGenere",
    "ResultatLecture",
    "decrire_modifications",
    "generer_rapport",
    "generer_depuis_besoin",
    "lire_rapport",
    "modifier_rapport",
]
