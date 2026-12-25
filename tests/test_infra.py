"""Controles sur le code Terraform, sans compte AWS.

Ce que `terraform validate` ne voit pas : un fichier peut etre du HCL
parfaitement correct et produire un document que l'API AWS refuse. Ces
controles portent donc sur ce qui se joue apres le rendu.
"""

from __future__ import annotations

import re
from pathlib import Path

INFRA = Path(__file__).resolve().parents[1] / "infra"

OUVERTURE = re.compile(r"\s*\{\s*")
FERMETURE = re.compile(r"\s*\},?\s*")


def _objets_vides(texte: str) -> list[int]:
    """Les lignes ou un objet ne contient que des commentaires."""
    lignes = texte.splitlines()
    vides = []
    for i, ligne in enumerate(lignes):
        if not OUVERTURE.fullmatch(ligne):
            continue
        j = i + 1
        while j < len(lignes) and (
            not lignes[j].strip() or lignes[j].strip().startswith("#")
        ):
            j += 1
        if j < len(lignes) and FERMETURE.fullmatch(lignes[j]):
            vides.append(i + 1)
    return vides


def test_la_livraison_peut_relire_ce_qu_elle_ecrit() -> None:
    """Terraform relit chaque ressource apres l'avoir creee.

    Cas vecu le 25/12/2026 : la politique du role de l'agent a bien ete
    ecrite, puis la creation a echoue sur un refus de `iam:GetRolePolicy`.
    Un droit d'ecriture sans son droit de lecture ne casse donc rien a
    l'ecriture : il casse la verification qui suit, ce qui est plus
    deroutant encore.
    """
    texte = (INFRA / "bootstrap" / "livraison.tf").read_text(encoding="utf-8")
    manquants = [
        f"iam:{ecrire} sans iam:{lire}"
        for ecrire, lire in (
            ("PutRolePolicy", "GetRolePolicy"),
            ("CreateRole", "GetRole"),
            ("AttachRolePolicy", "ListAttachedRolePolicies"),
        )
        if f'"iam:{ecrire}"' in texte and f'"iam:{lire}"' not in texte
    ]
    assert not manquants, f"droits d'ecriture sans lecture : {manquants}"


def test_aucun_objet_vide_dans_les_politiques() -> None:
    """Un commentaire seul dans un objet devient « {} » apres jsonencode.

    Cas vecu le 25/12/2026 : un commentaire place dans la liste Statement
    d'une politique IAM a fait echouer toute la creation, sur un message
    laconique — « MalformedPolicyDocument: Syntax errors in policy » — et
    apres vingt ressources deja creees. Ni terraform validate ni les tests
    de plan simules ne pouvaient le voir : le HCL etait correct, et c'est
    IAM qui tranchait. Le commentaire va au-dessus de l'objet, pas dedans.
    """
    fautifs = {
        str(f.relative_to(INFRA)): lignes
        for f in sorted(INFRA.rglob("*.tf"))
        if (lignes := _objets_vides(f.read_text(encoding="utf-8")))
    }
    assert not fautifs, f"objets vides (commentaires seuls) : {fautifs}"
