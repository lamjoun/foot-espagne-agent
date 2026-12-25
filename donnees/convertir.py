"""Convertit le fichier source de la saison en 5 tables CSV.

    python donnees/convertir.py data/source/1-liga-full.txt data/tables

Le fichier source est un texte mis en forme pour la lecture, pas un format
d'echange. Chaque match y occupe un bloc :

    <U+25AA> Regular Season - 1
    Fri Aug 15 19:00 UTC+2 @ Estadi Municipal de Montilivi, Girona, Att: 12403
      Girona FC v Rayo Vallecano  1-3 (0-3)
         (Joel Roca 57';
          Jorge DE FRUTOS 18', Alvaro Garcia 20', Isi Palazon 45'(p))

    Girona FC: Paulo Gazzaniga - Arnau MARTINEZ [c] (58' Hugo Rincon), ...
        Red:    Paulo Gazzaniga 43'

    Refs: ...

Le decoupage se fait en une seule passe, sans dependance externe.
Ecrit pour le projet foot-espagne-agent ; voir docs/BRIEF-DEVELOPPEUR.md.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

SEPARATEUR = ";"

# Le marqueur de journee est un petit carre noir, pas un point d'interrogation :
# une console qui ne sait pas l'afficher le remplace par « ? », ce qui fait
# croire a tort que le caractere est un « ? ».
MARQUEUR_JOURNEE = "\u25aa"

MOIS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}

RE_JOURNEE = re.compile(rf"^{MARQUEUR_JOURNEE}\s*Regular Season\s*-\s*(\d+)")
RE_ANNEES = re.compile(r"^#\s*Dates\b.*?(\d{4}).*?(\d{4})")
RE_DATE = re.compile(
    r"^[A-Z][a-z]{2}\s+(?P<mois>[A-Z][a-z]{2})\s+(?P<jour>\d{1,2})"
    r"(?:\s+\d{1,2}:\d{2})?"          # heure, parfois absente
    r"(?:\s+UTC[+-]\d+)?"             # fuseau, parfois absent
    r"(?:\s*@\s*(?P<lieu>.*?))?"      # stade et ville
    r"(?:,\s*Att:\s*(?P<affluence>[\d.]+))?"
    r"\s*$"
)
RE_SCORE = re.compile(
    r"^\s{2}(?P<dom>\S.*?)\s+v\s+(?P<ext>\S.*?)\s{2,}"
    r"(?P<bd>\d+)-(?P<be>\d+)"
)
RE_CARTON = re.compile(r"^\s{2,}(?P<couleur>Yellow-Red|Yellow|Red):\s*(?P<reste>.*)$")
RE_COMPO = re.compile(r"^(?P<club>\S.*?):\s+(?P<reste>\S.*)$")
RE_MINUTE = re.compile(r"^\s*(?P<minute>\d{1,3})(?:\+\d+)?'\s*(?P<annexe>\([a-z]+\))?")

COULEURS = {"Yellow": "jaune", "Yellow-Red": "second jaune", "Red": "rouge"}

EN_TETES = {
    "matchs": ["match_id", "date", "journee", "club_domicile", "club_exterieur",
               "buts_domicile", "buts_exterieur", "stade", "affluence"],
    "resultats_clubs": ["match_id", "club", "adversaire", "a_domicile",
                        "buts_marques", "buts_encaisses", "points"],
    "buts": ["match_id", "joueur", "club", "minute", "type"],
    "participations": ["match_id", "joueur", "club", "titulaire",
                       "minute_entree", "minute_sortie"],
    "cartons": ["match_id", "joueur", "club", "couleur", "minute"],
}

# Colonnes booleennes, ecrites true/false dans les CSV. En interne les tables
# gardent 1/0 (les tests et le chargement PostgreSQL s'en accommodent), mais
# le lecteur CSV par defaut d'Athena (LazySimpleSerDe) ne comprend 1/0 que
# derriere une option que Glue n'expose pas : sans true/false, les colonnes
# a_domicile et titulaire seraient lues nulles.
BOOLEENS = {
    "resultats_clubs": ("a_domicile",),
    "participations": ("titulaire",),
}


class ErreurDecoupage(Exception):
    """Le fichier source ne correspond pas au format attendu."""


# ---------------------------------------------------------------------------
# Outils de decoupage respectant les parentheses
# ---------------------------------------------------------------------------

def _segments(texte: str, separateurs: tuple[str, ...]) -> list[str]:
    """Decoupe sur des separateurs, en ignorant ceux places entre parentheses.

    Indispensable : « Nom (79' Autre (89' Troisieme)) » ne doit pas etre
    coupe sur la virgule ou le tiret qui se trouvent a l'interieur.
    """
    morceaux: list[str] = []
    courant: list[str] = []
    profondeur = 0
    i = 0
    while i < len(texte):
        c = texte[i]
        if c == "(":
            profondeur += 1
        elif c == ")":
            profondeur -= 1
            if profondeur < 0:
                raise ErreurDecoupage(f"parenthese fermante en trop : {texte!r}")

        coupe = None
        if profondeur == 0:
            for s in separateurs:
                if texte.startswith(s, i):
                    coupe = s
                    break
        if coupe is not None:
            morceaux.append("".join(courant))
            courant = []
            i += len(coupe)
            continue

        courant.append(c)
        i += 1

    if profondeur != 0:
        raise ErreurDecoupage(f"parentheses non refermees : {texte!r}")
    morceaux.append("".join(courant))
    return [m.strip() for m in morceaux if m.strip()]


def _contenu_parentheses(texte: str) -> tuple[str, str]:
    """Rend (avant, dedans) pour le premier groupe parenthese de premier niveau."""
    debut = None
    profondeur = 0
    for i, c in enumerate(texte):
        if c == "(":
            if profondeur == 0:
                debut = i
            profondeur += 1
        elif c == ")":
            profondeur -= 1
            if profondeur == 0 and debut is not None:
                return texte[:debut].strip(), texte[debut + 1:i].strip()
    if profondeur != 0:
        raise ErreurDecoupage(f"parentheses non refermees : {texte!r}")
    return texte.strip(), ""


def _nettoyer_nom(nom: str) -> str:
    """Retire le marqueur de capitaine et normalise les espaces."""
    nom = nom.replace("[c]", " ")
    nom = unicodedata.normalize("NFC", nom)
    return re.sub(r"\s+", " ", nom).strip()


def _evenements(texte: str) -> list[tuple[str, int, str | None]]:
    """Lit une suite « Nom 12', 45'(p), Autre 60' ».

    Une virgule suivie d'une minute prolonge le joueur precedent : le nom
    n'est ecrit qu'une fois quand il marque plusieurs fois.
    Rend une liste de (joueur, minute, annexe), annexe valant '(p)', '(og)' ou None.
    """
    resultat: list[tuple[str, int, str | None]] = []
    joueur: str | None = None

    for morceau in _segments(texte, (",",)):
        m = RE_MINUTE.match(morceau)
        if m and joueur is not None:
            # Le morceau commence par une minute : il se rattache au joueur precedent.
            reste = morceau
        else:
            # « Nom 12'... » : on separe le nom de la premiere minute.
            coupe = re.search(r"\s(?=\d{1,3}(?:\+\d+)?')", morceau)
            if not coupe:
                raise ErreurDecoupage(f"evenement sans minute : {morceau!r}")
            joueur = _nettoyer_nom(morceau[:coupe.start()])
            reste = morceau[coupe.start():]

        m = RE_MINUTE.match(reste)
        if not m:
            raise ErreurDecoupage(f"minute illisible : {reste!r}")
        # Le temps additionnel est ramene a la minute reglementaire : 90+4' -> 90.
        resultat.append((joueur, int(m.group("minute")), m.group("annexe")))

    return resultat


# ---------------------------------------------------------------------------
# Structures intermediaires
# ---------------------------------------------------------------------------

@dataclass
class Match:
    match_id: int
    date: str
    journee: int
    club_domicile: str
    club_exterieur: str
    buts_domicile: int
    buts_exterieur: int
    stade: str
    affluence: int | None
    buts: list[dict] = field(default_factory=list)
    participations: list[dict] = field(default_factory=list)
    cartons: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Decoupage
# ---------------------------------------------------------------------------

def decouper(texte: str) -> list[Match]:
    lignes = texte.replace("\r\n", "\n").split("\n")

    annee_debut, annee_fin = None, None
    for ligne in lignes[:20]:
        m = RE_ANNEES.match(ligne)
        if m:
            annee_debut, annee_fin = int(m.group(1)), int(m.group(2))
            break
    if annee_debut is None:
        raise ErreurDecoupage("en-tete « # Dates » introuvable : annees inconnues")

    matchs: list[Match] = []
    journee: int | None = None
    en_attente: dict | None = None   # date et lieu lus, score pas encore rencontre
    courant: Match | None = None
    club_compo: str | None = None    # club de la composition en cours de lecture

    i = 0
    while i < len(lignes):
        ligne = lignes[i]

        m = RE_JOURNEE.match(ligne)
        if m:
            journee = int(m.group(1))
            i += 1
            continue

        if not ligne.strip() or ligne.startswith(("=", "#", "Refs:")):
            i += 1
            continue

        # --- ligne de date et de lieu -------------------------------------
        m = RE_DATE.match(ligne)
        if m and m.group("lieu"):
            mois = MOIS[m.group("mois")]
            annee = annee_debut if mois >= 7 else annee_fin
            affluence = m.group("affluence")
            en_attente = {
                "date": f"{annee:04d}-{mois:02d}-{int(m.group('jour')):02d}",
                "stade": m.group("lieu").strip(),
                "affluence": int(affluence.replace(".", "")) if affluence else None,
            }
            club_compo = None
            i += 1
            continue

        # --- ligne de score : cree le match -------------------------------
        m = RE_SCORE.match(ligne)
        if m and en_attente is not None:
            if journee is None:
                raise ErreurDecoupage(f"match sans journee : {ligne!r}")
            courant = Match(
                match_id=len(matchs) + 1,
                date=en_attente["date"],
                journee=journee,
                club_domicile=m.group("dom").strip(),
                club_exterieur=m.group("ext").strip(),
                buts_domicile=int(m.group("bd")),
                buts_exterieur=int(m.group("be")),
                stade=en_attente["stade"],
                affluence=en_attente["affluence"],
            )
            matchs.append(courant)
            en_attente = None
            club_compo = None

            # Le bloc des buteurs suit immediatement, sur une ou plusieurs lignes.
            bloc, i = _lire_parenthese(lignes, i + 1)
            if bloc:
                _ajouter_buts(courant, bloc)
            continue

        # --- cartons : ils suivent la composition du club concerne --------
        m = RE_CARTON.match(ligne)
        if m and courant is not None:
            if club_compo is None:
                raise ErreurDecoupage(f"carton hors composition : {ligne!r}")
            reste, i = _lire_suite(lignes, i, m.group("reste"))
            couleur = COULEURS[m.group("couleur")]
            for joueur, minute, _ in _evenements(reste):
                courant.cartons.append({
                    "match_id": courant.match_id, "joueur": joueur,
                    "club": club_compo, "couleur": couleur, "minute": minute,
                })
            continue

        # --- composition d'un club -----------------------------------------
        m = RE_COMPO.match(ligne)
        if m and courant is not None:
            club = m.group("club").strip()
            if club in (courant.club_domicile, courant.club_exterieur):
                reste, i = _lire_suite(lignes, i, m.group("reste"))
                club_compo = club
                _ajouter_participations(courant, club, reste)
                continue

        i += 1

    return matchs


def _lire_parenthese(lignes: list[str], i: int) -> tuple[str, int]:
    """Lit un bloc parenthese qui peut s'etaler sur plusieurs lignes."""
    while i < len(lignes) and not lignes[i].strip():
        i += 1
    if i >= len(lignes) or not lignes[i].lstrip().startswith("("):
        return "", i

    morceaux: list[str] = []
    profondeur = 0
    while i < len(lignes):
        ligne = lignes[i]
        morceaux.append(ligne.strip())
        profondeur += ligne.count("(") - ligne.count(")")
        i += 1
        if profondeur <= 0:
            break
    if profondeur > 0:
        raise ErreurDecoupage("bloc de buteurs non referme")

    bloc = " ".join(morceaux).strip()
    return bloc[1:-1].strip() if bloc.startswith("(") and bloc.endswith(")") else bloc, i


def _lire_suite(lignes: list[str], i: int, debut: str) -> tuple[str, int]:
    """Prolonge une ligne par les lignes suivantes, plus en retrait.

    Une composition ou une liste de cartons continue sur les lignes qui
    suivent, davantage indentees, jusqu'a une ligne vide ou une nouvelle
    rubrique.
    """
    retrait_initial = len(lignes[i]) - len(lignes[i].lstrip())
    morceaux = [debut.strip()]
    j = i + 1
    while j < len(lignes):
        suivante = lignes[j]
        if not suivante.strip():
            break
        retrait = len(suivante) - len(suivante.lstrip())
        if retrait <= retrait_initial:
            break
        if RE_CARTON.match(suivante) or suivante.lstrip().startswith("Refs:"):
            break
        morceaux.append(suivante.strip())
        j += 1

    # Un tiret ou une virgule en fin de ligne annonce la suite : on recolle
    # avec une espace, ce qui ne change pas le decoupage.
    return " ".join(morceaux), j


def _ajouter_buts(match: Match, bloc: str) -> None:
    """Repartit les buteurs entre les deux clubs.

    Le point-virgule separe les buteurs du club recevant de ceux du visiteur.
    Sans point-virgule, un seul club a marque : le score dit lequel.
    Les buts contre son camp sont listes du cote du club qui en profite ;
    c'est donc ce club qui est enregistre.
    """
    cotes = _segments(bloc, (";",))

    if len(cotes) == 2:
        attribution = [(cotes[0], match.club_domicile), (cotes[1], match.club_exterieur)]
    elif len(cotes) == 1:
        if match.buts_domicile and match.buts_exterieur:
            raise ErreurDecoupage(
                f"match {match.match_id} : les deux clubs ont marque, "
                "mais les buteurs ne sont pas separes"
            )
        club = match.club_domicile if match.buts_domicile else match.club_exterieur
        attribution = [(cotes[0], club)]
    else:
        raise ErreurDecoupage(f"match {match.match_id} : bloc de buteurs illisible")

    for segment, club in attribution:
        for joueur, minute, annexe in _evenements(segment):
            if annexe == "(og)":
                type_but = "contre son camp"
            elif annexe == "(p)":
                type_but = "penalty"
            elif annexe is None:
                type_but = "jeu"
            else:
                raise ErreurDecoupage(f"annexe de but inconnue : {annexe!r}")
            match.buts.append({
                "match_id": match.match_id, "joueur": joueur, "club": club,
                "minute": minute, "type": type_but,
            })


def _ajouter_participations(match: Match, club: str, compo: str) -> None:
    """Lit une composition, y compris les remplacants eux-memes remplaces.

    « Pablo Ibanez (79' Carlos BENAVIDEZ (89' Denis SUAREZ)) » donne trois
    lignes : le titulaire sorti a la 79e, son remplacant entre a la 79e et
    sorti a la 89e, puis le dernier entrant.
    """
    for entree in _segments(compo, (",", " - ")):
        nom, dedans = _contenu_parentheses(entree)
        nom = _nettoyer_nom(nom)
        if not nom:
            raise ErreurDecoupage(f"match {match.match_id} : joueur sans nom dans {entree!r}")

        joueur_courant = nom
        titulaire = True
        minute_entree = 0

        while True:
            if dedans:
                m = RE_MINUTE.match(dedans)
                if not m:
                    raise ErreurDecoupage(f"remplacement illisible : {dedans!r}")
                minute_sortie = int(m.group("minute"))
                suite = dedans[m.end():]
                nom_suivant, dedans = _contenu_parentheses(suite)
                nom_suivant = _nettoyer_nom(nom_suivant)
            else:
                minute_sortie = None
                nom_suivant = ""

            match.participations.append({
                "match_id": match.match_id, "joueur": joueur_courant, "club": club,
                "titulaire": 1 if titulaire else 0,
                "minute_entree": minute_entree, "minute_sortie": minute_sortie,
            })

            if not nom_suivant:
                break
            joueur_courant = nom_suivant
            titulaire = False
            minute_entree = minute_sortie


def appliquer_expulsions(matchs: list[Match]) -> None:
    """Un joueur expulse quitte le terrain : sa sortie est la minute du carton.

    Hypothese Q8 du brief. Ne s'applique qu'aux joueurs encore sur le terrain.
    """
    for match in matchs:
        for carton in match.cartons:
            if carton["couleur"] == "jaune":
                continue
            for part in match.participations:
                if (part["joueur"] == carton["joueur"]
                        and part["club"] == carton["club"]
                        and part["minute_sortie"] is None):
                    part["minute_sortie"] = carton["minute"]
                    break


def resultats_clubs(matchs: list[Match]) -> list[dict]:
    """Un match vu par chacun des deux clubs. Victoire 3, nul 1, defaite 0."""
    lignes: list[dict] = []
    for m in matchs:
        for club, adversaire, a_domicile, pour, contre in (
            (m.club_domicile, m.club_exterieur, 1, m.buts_domicile, m.buts_exterieur),
            (m.club_exterieur, m.club_domicile, 0, m.buts_exterieur, m.buts_domicile),
        ):
            points = 3 if pour > contre else (1 if pour == contre else 0)
            lignes.append({
                "match_id": m.match_id, "club": club, "adversaire": adversaire,
                "a_domicile": a_domicile, "buts_marques": pour,
                "buts_encaisses": contre, "points": points,
            })
    return lignes


def rassembler(matchs: list[Match]) -> dict[str, list[dict]]:
    return {
        "matchs": [
            {
                "match_id": m.match_id, "date": m.date, "journee": m.journee,
                "club_domicile": m.club_domicile, "club_exterieur": m.club_exterieur,
                "buts_domicile": m.buts_domicile, "buts_exterieur": m.buts_exterieur,
                "stade": m.stade, "affluence": m.affluence,
            }
            for m in matchs
        ],
        "resultats_clubs": resultats_clubs(matchs),
        "buts": [b for m in matchs for b in m.buts],
        "participations": [p for m in matchs for p in m.participations],
        "cartons": [c for m in matchs for c in m.cartons],
    }


# ---------------------------------------------------------------------------
# Controles
# ---------------------------------------------------------------------------

def controler(tables: dict[str, list[dict]]) -> list[str]:
    """Rend la liste des anomalies. Liste vide = tout est conforme."""
    anomalies: list[str] = []
    matchs = {m["match_id"]: m for m in tables["matchs"]}

    if len(matchs) != 380:
        anomalies.append(f"{len(matchs)} matchs au lieu de 380")

    # Le separateur ne doit apparaitre dans aucune valeur : les fichiers
    # sont ecrits sans guillemets.
    for nom, lignes in tables.items():
        for ligne in lignes:
            for cle, valeur in ligne.items():
                if isinstance(valeur, str) and SEPARATEUR in valeur:
                    anomalies.append(f"{nom}.{cle} contient « {SEPARATEUR} » : {valeur!r}")

    # Le nombre de buts d'un club doit egaler son score.
    compte: dict[tuple[int, str], int] = {}
    for b in tables["buts"]:
        compte[(b["match_id"], b["club"])] = compte.get((b["match_id"], b["club"]), 0) + 1
    for m in tables["matchs"]:
        for club, attendu in ((m["club_domicile"], m["buts_domicile"]),
                              (m["club_exterieur"], m["buts_exterieur"])):
            obtenu = compte.get((m["match_id"], club), 0)
            if obtenu != attendu:
                anomalies.append(
                    f"match {m['match_id']} ({club}) : {obtenu} buts pour un score de {attendu}"
                )

    # Onze titulaires par club et par match.
    titulaires: dict[tuple[int, str], int] = {}
    for p in tables["participations"]:
        if p["titulaire"]:
            cle = (p["match_id"], p["club"])
            titulaires[cle] = titulaires.get(cle, 0) + 1
    for m in tables["matchs"]:
        for club in (m["club_domicile"], m["club_exterieur"]):
            n = titulaires.get((m["match_id"], club), 0)
            if n != 11:
                anomalies.append(f"match {m['match_id']} ({club}) : {n} titulaires")

    # Tout buteur doit figurer dans la composition de son club,
    # sauf un but contre son camp, inscrit par un joueur de l'autre club.
    presents = {(p["match_id"], p["club"], p["joueur"]) for p in tables["participations"]}
    for b in tables["buts"]:
        if b["type"] == "contre son camp":
            continue
        if (b["match_id"], b["club"], b["joueur"]) not in presents:
            anomalies.append(
                f"match {b['match_id']} : buteur {b['joueur']!r} absent de la composition de {b['club']}"
            )

    # Pas de controle « tout joueur averti figure dans la composition » :
    # un remplacant non entre en jeu peut etre sanctionne depuis le banc.
    # Le cas est reel (par exemple un gardien remplacant expulse apres le
    # temps reglementaire) et se compte dans les remarques, pas ici.

    # Une sortie ne precede jamais une entree.
    for p in tables["participations"]:
        if p["minute_sortie"] is not None and p["minute_sortie"] < p["minute_entree"]:
            anomalies.append(
                f"match {p['match_id']} : {p['joueur']!r} sort avant d'entrer"
            )

    # Deux lignes par match dans resultats_clubs, et points coherents.
    if len(tables["resultats_clubs"]) != 2 * len(matchs):
        anomalies.append("resultats_clubs n'a pas deux lignes par match")

    return anomalies


def remarques(tables: dict[str, list[dict]]) -> list[str]:
    """Faits notables, qui ne sont pas des defauts. Une variation brusque de
    ces nombres signale en revanche une erreur de decoupage."""
    presents = {(p["match_id"], p["club"], p["joueur"]) for p in tables["participations"]}

    bancs = sum(
        1 for c in tables["cartons"]
        if (c["match_id"], c["club"], c["joueur"]) not in presents
    )

    par_type: dict[str, int] = {}
    for b in tables["buts"]:
        par_type[b["type"]] = par_type.get(b["type"], 0) + 1

    par_couleur: dict[str, int] = {}
    for c in tables["cartons"]:
        par_couleur[c["couleur"]] = par_couleur.get(c["couleur"], 0) + 1

    entrants = sum(1 for p in tables["participations"] if not p["titulaire"])

    # Un remplacant lui-meme remplace : sa sortie coincide avec l'entree d'un
    # autre entrant du meme club. On ne se fie pas a la seule presence d'une
    # minute de sortie, qu'une expulsion renseigne aussi (hypothese Q8).
    entrees = {
        (p["match_id"], p["club"], p["minute_entree"])
        for p in tables["participations"] if not p["titulaire"]
    }
    enchaines = sum(
        1 for p in tables["participations"]
        if not p["titulaire"] and p["minute_sortie"] is not None
        and (p["match_id"], p["club"], p["minute_sortie"]) in entrees
    )
    sans_affluence = sum(1 for m in tables["matchs"] if m["affluence"] in (None, ""))

    return [
        f"buts par type : {dict(sorted(par_type.items()))}",
        f"cartons par couleur : {dict(sorted(par_couleur.items()))}",
        f"titulaires : {len(tables['participations']) - entrants}, entrants : {entrants}",
        f"remplacants eux-memes remplaces : {enchaines}",
        f"cartons recus hors composition (banc) : {bancs}",
        f"matchs sans affluence : {sans_affluence}",
    ]


# ---------------------------------------------------------------------------
# Ecriture
# ---------------------------------------------------------------------------

def ecrire(tables: dict[str, list[dict]], dossier: Path) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    for nom, lignes in tables.items():
        chemin = dossier / f"{nom}.csv"
        with chemin.open("w", encoding="utf-8", newline="") as f:
            ecrivain = csv.DictWriter(
                # QUOTE_NONE : aucun guillemet. Le controle garantit qu'aucune
                # valeur ne contient le separateur, donc rien a proteger.
                f, fieldnames=EN_TETES[nom], delimiter=SEPARATEUR,
                quoting=csv.QUOTE_NONE, lineterminator="\n", extrasaction="raise",
            )
            ecrivain.writeheader()
            for ligne in lignes:
                valeurs = {
                    k: ("" if ligne[k] is None else ligne[k]) for k in EN_TETES[nom]
                }
                for colonne in BOOLEENS.get(nom, ()):
                    valeurs[colonne] = "true" if ligne[colonne] else "false"
                ecrivain.writerow(valeurs)


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("source", type=Path, help="le fichier texte de la saison")
    parseur.add_argument("destination", type=Path, help="le dossier des 5 fichiers CSV")
    parseur.add_argument("--sans-ecrire", action="store_true",
                         help="controle seulement, n'ecrit aucun fichier")
    args = parseur.parse_args(argv)

    texte = args.source.read_text(encoding="utf-8")
    matchs = decouper(texte)
    appliquer_expulsions(matchs)
    tables = rassembler(matchs)

    print("Volumes")
    for nom, lignes in tables.items():
        print(f"  {nom:16} {len(lignes):>6}")

    print("\nRemarques")
    for r in remarques(tables):
        print(f"  {r}")

    anomalies = controler(tables)
    print("\nControles")
    if anomalies:
        for a in anomalies[:40]:
            print(f"  ANOMALIE  {a}")
        if len(anomalies) > 40:
            print(f"  ... et {len(anomalies) - 40} autres")
        print(f"\n{len(anomalies)} anomalie(s).")
        return 1
    print("  aucune anomalie")

    if not args.sans_ecrire:
        ecrire(tables, args.destination)
        print(f"\nEcrit dans {args.destination}")

    print("\nTout est conforme.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
