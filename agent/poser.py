"""Pose une ou plusieurs questions a l'agent, depuis la ligne de commande.

    python agent/poser.py "Qui sont les 3 meilleurs buteurs ?"
    python agent/poser.py "Qui sont les 3 meilleurs buteurs ?" "Et le premier a l'exterieur ?"
    python agent/poser.py            (mode discussion, une question par ligne)

Plusieurs questions passees d'un coup forment une seule discussion : la
seconde peut donc s'appuyer sur la premiere.

C'est l'equivalent en local de ce que la page web fera en production. Le
code appele est exactement le meme.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent.agent import Discussion  # noqa: E402


def afficher(question: str, reponse, montrer_sql: bool) -> None:
    print(f"\n> {question}")
    print(f"  {reponse.texte}")
    if reponse.graphique:
        print(f"  [graphique : {reponse.graphique}]")
    if montrer_sql:
        for sql in reponse.requetes:
            print(f"  [sql] {sql}")


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("questions", nargs="*", help="les questions a poser")
    parseur.add_argument("--sans-sql", action="store_true",
                         help="ne pas afficher les requetes utilisees")
    args = parseur.parse_args(argv)

    discussion = Discussion()
    montrer_sql = not args.sans_sql

    if args.questions:
        for question in args.questions:
            afficher(question, discussion.poser(question), montrer_sql)
        return 0

    print("Mode discussion. Une question par ligne, ligne vide pour sortir.")
    while True:
        try:
            question = input("\n? ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not question:
            return 0
        afficher(question, discussion.poser(question), montrer_sql)


if __name__ == "__main__":
    sys.exit(main())
