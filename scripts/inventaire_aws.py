"""Inventaire, en lecture seule, de ce que le projet a laisse sur AWS.

    python -m scripts.inventaire_aws                  liste tout (code 0)
    python -m scripts.inventaire_aws --attendu socle  echoue s'il reste autre chose que le socle
    python -m scripts.inventaire_aws --attendu rien   echoue s'il reste quoi que ce soit

Deux sources se completent :

  - les ressources nommees d'apres le projet (prefixes foot-espagne-,
    foot_espagne_, /foot-espagne), interrogees service par service - y compris
    celles que l'API d'etiquetage ne voit pas (SSM, journaux, budgets,
    AgentCore, Cognito) ;
  - Resource Groups Tagging API, filtree sur l'etiquette
    projet=foot-espagne-agent, qui rattrape ce qui aurait echappe aux noms.

Ce que le bouton « Supprimer de AWS » ne detruit pas, appele ici le socle :
le seau d'etat Terraform, le registre d'images de l'agent, le role de
livraison et son fournisseur OIDC, et l'alerte de budget. Tout le reste doit
avoir disparu apres `infra/ci.sh supprimer` ; le socle ne part qu'avec
`infra/ci.sh supprimer-socle`, lance a la main.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from typing import Any, Callable, Iterator

NOM = "foot-espagne-agent"

# La region de la demo, en un seul endroit.
#
# Constate le 25/12/2026 : elle etait citee en clair a trois endroits et
# nommee REGION a un quatrieme, ou elle n'existait pas — l'inventaire
# s'arretait sur « NameError: name 'REGION' is not defined ». Le defaut ne
# pouvait se voir qu'a l'execution, et aucun test ne lancait main().
REGION = "eu-west-3"
# Le socle (bootstrap) porte le prefixe court foot-espagne : foot-espagne-alerte,
# foot-espagne-livraison, foot-espagne-etat-<hex> ; foot-espagne-agent est le
# premier des noms foot-espagne-* (registre de l'agent, page, donnees).
SOCLE = "foot-espagne"
PREFIXE_NOM = "foot-espagne-"
PREFIXE_RUNTIME = "foot_espagne_"
PREFIXE_SSM = "/foot-espagne"

@dataclass(frozen=True)
class Entree:
    """Une ressource trouvee. `socle` dit si elle survit a l'application."""

    cle: str
    description: str
    socle: bool = False


def _pages(
    appel: Callable[..., dict[str, Any]],
    items: str,
    jeton: str = "NextToken",
    parametre_jeton: str | None = None,
    **params: Any,
) -> Iterator[dict[str, Any]]:
    """Parcourt une API paginee, quel que soit le nom de son jeton."""
    suivant = parametre_jeton or jeton
    while True:
        reponse = appel(**params)
        yield from reponse.get(items, [])
        valeur = reponse.get(jeton)
        if not valeur:
            return
        params = {**params, suivant: valeur}


def cle_depuis_arn(arn: str) -> str | None:
    """Traduit un ARN en cle d'inventaire, quand la forme est connue.

    Sert a reconnaitre, dans la liste des ressources etiquetees, celles que
    l'inventaire nomme par ailleurs : sans cela, chaque ressource apparaitrait
    deux fois, une fois avec son statut de socle et une fois sans.
    """
    if arn.startswith("arn:"):
        pass
    else:
        return None

    m = re.match(r"^arn:[^:]+:s3:::([^/]+)$", arn)
    if m:
        return f"s3:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:ecr:[^:]+:[^:]+:repository/(.+)$", arn)
    if m:
        return f"ecr:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:lambda:[^:]+:[^:]+:function:([^:]+)", arn)
    if m:
        return f"lambda:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:iam::[^:]+:role/(.+)$", arn)
    if m:
        return f"iam:role/{m.group(1)}"
    m = re.match(r"^arn:[^:]+:iam::[^:]+:oidc-provider/(.+)$", arn)
    if m:
        return f"iam:oidc/{m.group(1)}"
    m = re.match(r"^arn:[^:]+:budgets::[^:]+:budget/(.+)$", arn)
    if m:
        return f"budgets:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:glue:[^:]+:[^:]+:database/(.+)$", arn)
    if m:
        return f"glue:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:glue:[^:]+:[^:]+:table/([^/]+)/", arn)
    if m:
        # Les tables vivent dans la base : la supprimer les emporte.
        return f"glue:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:athena:[^:]+:[^:]+:workgroup/(.+)$", arn)
    if m:
        return f"athena:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:logs:[^:]+:[^:]+:log-group:(.+?)(?::\*)?$", arn)
    if m:
        return f"logs:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:ssm:[^:]+:[^:]+:parameter(.+)$", arn)
    if m:
        return f"ssm:{m.group(1)}"
    m = re.match(r"^arn:[^:]+:cognito-idp:[^:]+:[^:]+:userpool/([^:]+)$", arn)
    if m:
        return f"cognito-idp:pool/{m.group(1)}"
    m = re.match(
        r"^arn:[^:]+:bedrock-agentcore:[^:]+:[^:]+:runtime/"
        r"([a-zA-Z][a-zA-Z0-9_]*)-[a-zA-Z0-9]{10}/runtime-endpoint/([a-zA-Z][a-zA-Z0-9_]*)$",
        arn,
    )
    if m:
        return f"agentcore:endpoint/{m.group(1)}/{m.group(2)}"
    m = re.match(
        r"^arn:[^:]+:bedrock-agentcore:[^:]+:[^:]+:runtime/"
        r"([a-zA-Z][a-zA-Z0-9_]*)-[a-zA-Z0-9]{10}$",
        arn,
    )
    if m:
        return f"agentcore:runtime/{m.group(1)}"
    # L'identite de charge de travail est creee par AgentCore lui-meme, en
    # meme temps que le runtime : elle n'est dans aucun fichier Terraform.
    m = re.match(
        r"^arn:[^:]+:bedrock-agentcore:[^:]+:[^:]+:"
        r"workload-identity-directory/[^/]+/workload-identity/"
        r"([a-zA-Z][a-zA-Z0-9_]*)-[a-zA-Z0-9]{10}$",
        arn,
    )
    if m:
        return f"agentcore:identite/{m.group(1)}"
    return None


def collecter(
    client: Callable[..., Any],
    compte: str,
    region: str = REGION,
    partition: str = "aws",
) -> list[Entree]:
    """Interroge AWS et rend l'inventaire trie par cle."""
    entrees: dict[str, Entree] = {}

    def ajouter(cle: str, description: str, socle: bool = False) -> None:
        if cle not in entrees:
            entrees[cle] = Entree(cle, description, socle)

    # --- S3 : seaux ------------------------------------------------
    s3 = client("s3")
    for seau in s3.list_buckets().get("Buckets", []):
        nom = seau["Name"]
        if not nom.startswith(PREFIXE_NOM):
            continue
        # Seul le seau d'etat (foot-espagne-etat-<8 hex>) survit a l'application.
        est_socle = nom.startswith("foot-espagne-etat-")
        ajouter(
            f"s3:{nom}",
            "seau d'etat Terraform (socle)" if est_socle else "seau de donnees de l'application",
            est_socle,
        )

    # --- ECR : registres d'images ----------------------------------
    ecr = client("ecr")
    for depot in _pages(
        lambda **k: ecr.describe_repositories(**k), "repositories", jeton="nextToken"
    ):
        nom = depot["repositoryName"]
        if not nom.startswith(PREFIXE_NOM):
            continue
        # Registre du socle : foot-espagne-agent (image de l'agent) ; celui de
        # la page s'appelle foot-espagne-agent-page et vit dans la pile demo.
        est_socle = nom == NOM
        ajouter(
            f"ecr:{nom}",
            "registre d'images de l'agent (socle)" if est_socle else "registre d'images de la page",
            est_socle,
        )

    # --- Lambda : fonctions et URL ---------------------------------
    lam = client("lambda")
    for fonction in _pages(
        lambda **k: lam.list_functions(**k),
        "Functions",
        jeton="NextMarker",
        parametre_jeton="Marker",
    ):
        nom = fonction["FunctionName"]
        if not nom.startswith(PREFIXE_NOM):
            continue
        ajouter(f"lambda:{nom}", "fonction Lambda de la page")
        try:
            urls = lam.list_function_url_configs(FunctionName=nom).get(
                "FunctionUrlConfigs", []
            )
        except Exception:  # noqa: BLE001 - l'URL a pu partir avec la fonction
            urls = []
        if urls:
            ajouter(f"lambda-url:{nom}", "URL publique de la page")

    # --- AgentCore : runtime et points d'entree --------------------
    controleur = client("bedrock-agentcore-control")
    for runtime in _pages(
        lambda **k: controleur.list_agent_runtimes(**k),
        "agentRuntimes",
        jeton="nextToken",
    ):
        nom = runtime["agentRuntimeName"]
        if not nom.startswith(PREFIXE_RUNTIME):
            continue
        ajouter(f"agentcore:runtime/{nom}", "runtime AgentCore de l'agent")
        try:
            endpoints = _pages(
                lambda **k: controleur.list_agent_runtime_endpoints(**k),
                "runtimeEndpoints",
                jeton="nextToken",
                agentRuntimeId=runtime["agentRuntimeId"],
            )
        except Exception:  # noqa: BLE001 - le runtime a pu partir entre-temps
            endpoints = iter(())
        for endpoint in endpoints:
            nom_endpoint = endpoint["name"]
            # AgentCore cree d'office un point d'entree DEFAULT a cote du
            # notre : il n'est declare nulle part, et il part avec le runtime.
            ajouter(
                f"agentcore:endpoint/{nom}/{nom_endpoint}",
                "point d'entree DEFAULT, cree par AgentCore"
                if nom_endpoint == "DEFAULT"
                else "point d'entree du runtime AgentCore",
            )

    # --- AgentCore : identites de charge de travail ----------------
    # Creees par le service avec le runtime, hors de l'etat Terraform : sans
    # ce scan, elles ne sortaient que par l'etiquette, sans etre nommees.
    try:
        identites = _pages(
            lambda **k: controleur.list_workload_identities(**k),
            "workloadIdentities",
            jeton="nextToken",
        )
    except Exception:  # noqa: BLE001 - API absente d'une region ou d'une version
        identites = iter(())
    for identite in identites:
        nom = identite.get("name", "")
        if not nom.startswith(PREFIXE_RUNTIME):
            continue
        ajouter(
            f"agentcore:identite/{nom.rsplit('-', 1)[0]}",
            "identite de charge de travail, creee par AgentCore",
        )

    # --- Athena : groupes de travail -------------------------------
    athena = client("athena")
    for groupe in _pages(lambda **k: athena.list_work_groups(**k), "WorkGroups"):
        nom = groupe["Name"]
        if nom.startswith(PREFIXE_NOM):
            ajouter(f"athena:{nom}", "groupe de travail Athena")

    # --- Glue : bases du catalogue ---------------------------------
    glue = client("glue")
    for base in _pages(lambda **k: glue.get_databases(**k), "DatabaseList"):
        nom = base["Name"]
        if nom.startswith(PREFIXE_RUNTIME) or nom.startswith(PREFIXE_NOM):
            ajouter(f"glue:{nom}", "base Glue du catalogue Athena")

    # --- Cognito : pools, domaines ---------------------------------
    cognito = client("cognito-idp")
    for pool in _pages(
        lambda **k: cognito.list_user_pools(MaxResults=60, **k), "UserPools"
    ):
        nom = pool["Name"]
        if nom.startswith(PREFIXE_NOM):
            ajouter(f"cognito-idp:pool/{pool['Id']}", f"pool Cognito ({nom})")
    domaine = f"{NOM}-{compte}"
    try:
        reponse = cognito.describe_user_pool_domain(Domain=domaine)
        if reponse.get("DomainDescription", {}).get("Domain"):
            ajouter(f"cognito-idp:domaine/{domaine}", "domaine heberge Cognito")
    except Exception:  # noqa: BLE001 - ResourceNotFoundException si absent
        pass

    # --- SSM : parametres (noms seulement, jamais les valeurs) -----
    ssm = client("ssm")
    for parametre in _pages(
        lambda **k: ssm.describe_parameters(
            ParameterFilters=[
                {"Key": "Name", "Option": "BeginsWith", "Values": [PREFIXE_SSM]}
            ],
            **k,
        ),
        "Parameters",
    ):
        nom = parametre["Name"]
        if nom.startswith(PREFIXE_SSM):
            ajouter(
                f"ssm:{nom}",
                "parametre SSM (cle LLM, modele ou configuration Cognito)",
            )

    # --- Journaux CloudWatch ---------------------------------------
    journaux = client("logs")
    for prefixe in ("/aws/lambda/foot-espagne-", "/aws/bedrock-agentcore/runtimes/foot_espagne"):
        for groupe in _pages(
            lambda **k: journaux.describe_log_groups(logGroupNamePrefix=prefixe, **k),
            "logGroups",
        ):
            nom = groupe["logGroupName"]
            ajouter(f"logs:{nom}", "groupe de journaux CloudWatch")

    # --- Budgets ---------------------------------------------------
    budgets = client("budgets")
    for budget in _pages(
        lambda **k: budgets.describe_budgets(AccountId=compte, **k), "Budgets"
    ):
        nom = budget["BudgetName"]
        if not nom.startswith(PREFIXE_NOM):
            continue
        est_socle = nom == f"{SOCLE}-alerte"
        ajouter(
            f"budgets:{nom}",
            "alerte de budget (socle)" if est_socle else "budget du projet",
            est_socle,
        )

    # --- IAM : roles et fournisseur OIDC ---------------------------
    iam = client("iam")
    for role in _pages(
        lambda **k: iam.list_roles(**k), "Roles", jeton="Marker", parametre_jeton="Marker"
    ):
        nom = role["RoleName"]
        if not nom.startswith(PREFIXE_NOM):
            continue
        est_socle = nom == f"{SOCLE}-livraison"
        ajouter(
            f"iam:role/{nom}",
            "role de livraison GitHub Actions (socle)" if est_socle else "role du projet",
            est_socle,
        )
    for fournisseur in iam.list_open_id_connect_providers().get(
        "OpenIDConnectProviderList", []
    ):
        arn = fournisseur["Arn"]
        if arn.endswith(":oidc-provider/token.actions.githubusercontent.com"):
            ajouter(
                "iam:oidc/token.actions.githubusercontent.com",
                "fournisseur OIDC GitHub Actions (socle)",
                True,
            )

    # --- Etiquette projet : ce que les scans ci-dessus auraient rate.
    #
    # Attention : cet index est tenu a jour de facon differee. Apres une
    # suppression, il continue d'annoncer des ressources qui n'existent plus
    # - un pool Cognito detruit depuis plusieurs minutes y figurait encore,
    # et faisait echouer la suppression a tort (25/12/2026). Chaque reponse
    # est donc confirmee par un appel direct au service quand on sait le
    # faire ; dans le doute, on garde la ressource, le garde-fou reste du
    # cote severe.
    etiquetage = client("resourcegroupstaggingapi")
    for ressource in _pages(
        lambda **k: etiquetage.get_resources(
            TagFilters=[{"Key": "projet", "Values": [NOM]}], **k
        ),
        "ResourceTagMappingList",
        jeton="PaginationToken",
        parametre_jeton="PaginationToken",
    ):
        arn = ressource["ResourceARN"]
        cle = cle_depuis_arn(arn)
        if cle is not None and cle in entrees:
            continue
        if not existe_vraiment(arn, client):
            continue
        ajouter(
            f"etiquette:{arn}",
            "ressource etiquetee projet=foot-espagne-agent, non reconnue par son nom",
        )

    return sorted(entrees.values(), key=lambda e: e.cle)


def existe_vraiment(arn: str, client: Callable[..., Any]) -> bool:
    """La ressource annoncee par l'index existe-t-elle encore ?

    Rend True des qu'il y a le moindre doute : une erreur de droits, un
    service qu'on ne sait pas interroger, un ARN d'une autre forme. Seul un
    « n'existe pas » explicite fait disparaitre une ligne de l'inventaire.
    C'est volontairement asymetrique - mieux vaut signaler une ressource
    deja partie que taire une ressource oubliee, qui coute.
    """
    morceaux = arn.split(":")
    if len(morceaux) < 6:
        return True
    service, ressource = morceaux[2], morceaux[5]

    try:
        if service == "cognito-idp" and ressource.startswith("userpool/"):
            client("cognito-idp").describe_user_pool(
                UserPoolId=ressource.split("/", 1)[1]
            )
            return True
        if service == "lambda" and ressource.startswith("function"):
            client("lambda").get_function(FunctionName=arn)
            return True
        if service == "s3":
            client("s3").head_bucket(Bucket=ressource)
            return True
    except Exception as erreur:  # noqa: BLE001 - voir la regle ci-dessus
        nom = type(erreur).__name__
        absent = (
            "NotFound" in nom
            or "NoSuchEntity" in nom
            or "404" in str(erreur)
            or "does not exist" in str(erreur)
        )
        return not absent

    return True


def regions_actives(client: Callable[..., Any]) -> list[str]:
    """Les regions activees sur le compte, hors celle deja balayee."""
    ec2 = client("ec2")
    regions = [
        r["RegionName"]
        for r in ec2.describe_regions(AllRegions=False).get("Regions", [])
        if r.get("OptInStatus") != "not-opted-in"
    ]
    return sorted(r for r in regions if r != REGION)


def collecter_autres_regions(
    client: Callable[..., Any], regions: list[str], connues: set[str] | None = None
) -> list[Entree]:
    """Cherche l'etiquette du projet dans les autres regions.

    Tout est cense vivre en eu-west-3 : ce balayage ne sert qu'a le prouver.
    L'API d'etiquetage est regionale, d'ou un appel par region. On ne scrute
    pas les noms ailleurs : une ressource creee par Terraform porte
    l'etiquette, c'est la seule chose dont on ait besoin ici.

    `connues` evite les doublons : les ressources globales (budget, OIDC)
    repondent depuis us-east-1 alors qu'elles sont deja dans l'inventaire.
    """
    connues = connues or set()
    trouvees: dict[str, Entree] = {}
    for region in regions:
        etiquetage = client("resourcegroupstaggingapi", region_name=region)
        try:
            ressources = list(
                _pages(
                    lambda **k: etiquetage.get_resources(
                        TagFilters=[{"Key": "projet", "Values": [NOM]}], **k
                    ),
                    "ResourceTagMappingList",
                    jeton="PaginationToken",
                    parametre_jeton="PaginationToken",
                )
            )
        except Exception:  # noqa: BLE001 - region injoignable ou droit manquant
            continue
        for ressource in ressources:
            arn = ressource["ResourceARN"]
            cle = cle_depuis_arn(arn)
            if cle is not None and cle in connues:
                continue
            trouvees.setdefault(
                f"etiquette:{arn}",
                Entree(
                    f"etiquette:{arn}",
                    f"ressource etiquetee projet={NOM}, hors de {REGION} ({region})",
                ),
            )
    return sorted(trouvees.values(), key=lambda e: e.cle)


def controler(entrees: list[Entree], attendu: str | None) -> list[Entree]:
    """Rend les entrees qui contredisent l'attendu (vide si tout va bien).

    attendu vaut « socle » (seul le socle peut rester), « rien » (plus rien
    ne doit rester) ou None (simple liste, aucune contrainte).
    """
    if attendu is None:
        return []
    if attendu == "rien":
        return list(entrees)
    # attendu == "socle" : tout ce qui n'est pas du socle est en trop.
    return [entree for entree in entrees if not entree.socle]


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument(
        "--attendu",
        choices=["socle", "rien"],
        default=None,
        help="socle : seul le socle peut rester ; rien : plus rien ne doit rester.",
    )
    parseur.add_argument(
        "--toutes-regions",
        action="store_true",
        help=(
            "cherche aussi l'etiquette du projet dans les autres regions "
            "activees du compte (plus lent : un appel par region)."
        ),
    )
    args = parseur.parse_args(argv)

    try:
        import boto3

        identite = boto3.client("sts").get_caller_identity()
    except Exception as erreur:  # noqa: BLE001
        print(f"Inventaire impossible : AWS n'est pas joignable ({erreur}).")
        return 1
    compte = identite["Account"]
    partition = identite["Arn"].split(":")[1]

    def client(service: str, **kwargs: Any) -> Any:
        # Les budgets se lisent dans us-east-1, comme les autres appels globaux.
        region = "us-east-1" if service == "budgets" else REGION
        return boto3.client(service, region_name=kwargs.pop("region_name", region), **kwargs)

    entrees = collecter(client, compte, partition=partition)
    if args.toutes_regions:
        autres = regions_actives(client)
        print(f"Balayage des autres regions activees : {len(autres)}")
        ailleurs = collecter_autres_regions(client, autres, {e.cle for e in entrees})
        entrees = sorted(
            {e.cle: e for e in entrees + ailleurs}.values(), key=lambda e: e.cle
        )

    print(f"Inventaire du projet {NOM} (compte {compte}, {REGION})")
    for entree in entrees:
        marque = "socle      " if entree.socle else "application"
        print(f"  [{marque}] {entree.cle} - {entree.description}")
    nombre_socle = sum(1 for e in entrees if e.socle)
    print(
        f"\nBilan : {len(entrees)} ressource(s), dont {nombre_socle} du socle "
        f"et {len(entrees) - nombre_socle} hors socle."
    )

    restes = controler(entrees, args.attendu)
    if restes:
        print(f"\nArret : {len(restes)} ressource(s) ne devraient plus etre la :")
        for entree in restes:
            print(f"  - {entree.cle} - {entree.description}")
        return 1
    if args.attendu == "socle":
        print("\nConforme : seul le socle reste en place.")
    elif args.attendu == "rien":
        print("\nConforme : plus aucune ressource du projet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
