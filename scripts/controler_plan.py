"""Refuse un plan Terraform qui supprime ou remplace une ressource.

    terraform show -json demo.tfplan | python -m scripts.controler_plan

Le bouton « Creer et tester » ne doit jamais detruire : ni une table, ni un
objet S3, ni le registre, ni le runtime. Un remplacement (delete puis create)
est refuse aussi, car il efface d'abord. Seul `ci.sh supprimer`, apres
confirmation, appelle `terraform destroy` directement.
"""

from __future__ import annotations

import json
import sys
from typing import Any


def suppressions(plan: dict[str, Any]) -> list[str]:
    """Les adresses des ressources que le plan supprimerait ou remplacerait."""
    return [
        changement["address"]
        for changement in plan.get("resource_changes", [])
        if "delete" in changement.get("change", {}).get("actions", [])
    ]


def main() -> int:
    try:
        plan = json.load(sys.stdin)
    except json.JSONDecodeError as erreur:
        print(f"Arret : plan Terraform illisible ({erreur}).")
        return 1

    refus = suppressions(plan)
    if refus:
        print("Arret : ce plan supprimerait ou remplacerait :")
        for adresse in refus:
            print(f"  - {adresse}")
        return 1
    print("Plan accepte : aucune suppression.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
