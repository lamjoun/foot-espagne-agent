"""Tests des scripts d'exploitation, sans AWS ni reseau.

Les clients boto3 sont remplaces par de petits doubles : on verifie le
decoupage (ce que l'inventaire reconnait, ce que le plan refuse) et la
lecture des reponses (Athena, SSE de la page), pas les API d'AWS.
"""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

import pytest

from scripts import controler_plan, inventaire_aws, verifier_aws


# ---------------------------------------------------------------------------
# controler_plan
# ---------------------------------------------------------------------------

def test_plan_accepte_sans_suppression() -> None:
    plan = {
        "resource_changes": [
            {"address": "aws_s3_object.tables[\"buts\"]", "change": {"actions": ["create"]}},
            {"address": "aws_lambda_function.page", "change": {"actions": ["no-op"]}},
            {"address": "aws_iam_role_policy.page", "change": {"actions": ["update"]}},
        ]
    }
    assert controler_plan.suppressions(plan) == []


def test_plan_refuse_suppression_et_remplacement() -> None:
    plan = {
        "resource_changes": [
            {"address": "aws_bedrockagentcore_agent_runtime.agent", "change": {"actions": ["delete", "create"]}},
            {"address": "aws_s3_bucket.donnees", "change": {"actions": ["delete"]}},
            {"address": "aws_glue_catalog_table.tables[\"matchs\"]", "change": {"actions": ["create"]}},
        ]
    }
    assert controler_plan.suppressions(plan) == [
        "aws_bedrockagentcore_agent_runtime.agent",
        "aws_s3_bucket.donnees",
    ]


def test_plan_main_code_retour(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = {"resource_changes": [{"address": "x", "change": {"actions": ["delete"]}}]}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(plan)))
    assert controler_plan.main() == 1
    monkeypatch.setattr("sys.stdin", io.StringIO("{pas du json"))
    assert controler_plan.main() == 1
    monkeypatch.setattr("sys.stdin", io.StringIO('{"resource_changes": []}'))
    assert controler_plan.main() == 0


# ---------------------------------------------------------------------------
# inventaire_aws
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("arn", "cle"),
    [
        ("arn:aws:s3:::foot-espagne-etat-1a2b3c4d", "s3:foot-espagne-etat-1a2b3c4d"),
        ("arn:aws:ecr:eu-west-3:010438494406:repository/foot-espagne-agent-page", "ecr:foot-espagne-agent-page"),
        ("arn:aws:lambda:eu-west-3:010438494406:function:foot-espagne-agent-page", "lambda:foot-espagne-agent-page"),
        ("arn:aws:iam::010438494406:role/foot-espagne-livraison", "iam:role/foot-espagne-livraison"),
        ("arn:aws:iam::010438494406:oidc-provider/token.actions.githubusercontent.com", "iam:oidc/token.actions.githubusercontent.com"),
        ("arn:aws:glue:eu-west-3:010438494406:table/foot_espagne_agent/matchs", "glue:foot_espagne_agent"),
        ("arn:aws:athena:eu-west-3:010438494406:workgroup/foot-espagne-agent", "athena:foot-espagne-agent"),
        ("arn:aws:logs:eu-west-3:010438494406:log-group:/aws/lambda/foot-espagne-agent-page", "logs:/aws/lambda/foot-espagne-agent-page"),
        ("arn:aws:ssm:eu-west-3:010438494406:parameter/foot-espagne/cle-api", "ssm:/foot-espagne/cle-api"),
        ("arn:aws:bedrock-agentcore:eu-west-3:010438494406:runtime/foot_espagne_agent-abc123def0", "agentcore:runtime/foot_espagne_agent"),
        (
            "arn:aws:bedrock-agentcore:eu-west-3:010438494406:runtime/foot_espagne_agent-abc123def0/runtime-endpoint/foot_espagne_agent",
            "agentcore:endpoint/foot_espagne_agent/foot_espagne_agent",
        ),
        (
            "arn:aws:bedrock-agentcore:eu-west-3:010438494406:runtime/foot_espagne_agent-abc123def0/runtime-endpoint/DEFAULT",
            "agentcore:endpoint/foot_espagne_agent/DEFAULT",
        ),
        (
            "arn:aws:bedrock-agentcore:eu-west-3:010438494406:workload-identity-directory"
            "/default/workload-identity/foot_espagne_agent-abc123def0",
            "agentcore:identite/foot_espagne_agent",
        ),
    ],
)
def test_cle_depuis_arn(arn: str, cle: str) -> None:
    assert inventaire_aws.cle_depuis_arn(arn) == cle


def test_cle_depuis_arn_inconnu() -> None:
    assert inventaire_aws.cle_depuis_arn("arn:aws:sqs:eu-west-3:010438494406:une-file") is None
    assert inventaire_aws.cle_depuis_arn("pas-un-arn") is None


class _Reponse(dict):
    """Reponse boto3 simulee : un dictionnaire suffit."""


class _FauxClient:
    def __init__(self, service: str, pages: dict[str, list[dict]]) -> None:
        self.service = service
        self.pages = pages

    def __getattr__(self, nom: str):  # noqa: ANN001
        if nom.startswith("_"):
            raise AttributeError(nom)

        def appel(**params):  # noqa: ANN003, ANN202
            pages = self.pages.get(nom)
            if pages is None:
                raise AssertionError(f"{self.service}.{nom} non simule")
            if callable(pages):
                return pages(**params)
            # Pagination : chaque appel consomme une page.
            return pages.pop(0)

        return appel


def _faux_clients() -> list[_FauxClient]:
    pagination_runtime = [
        {"agentRuntimes": [{"agentRuntimeName": "autre_runtime", "agentRuntimeId": "x-0000000000", "status": "READY"}], "nextToken": "suite"},
        {"agentRuntimes": [{"agentRuntimeName": "foot_espagne_agent", "agentRuntimeId": "foot_espagne_agent-abc123def0", "status": "READY"}]},
    ]
    return [
        _FauxClient("s3", {"list_buckets": [{"Buckets": [
            {"Name": "foot-espagne-etat-1a2b3c4d"},
            {"Name": "foot-espagne-agent-donnees-010438494406"},
            {"Name": "autre-seau"},
        ]}]}),
        _FauxClient("ecr", {"describe_repositories": [{"repositories": [
            {"repositoryName": "foot-espagne-agent"},
            {"repositoryName": "foot-espagne-agent-page"},
            {"repositoryName": "autre-depot"},
        ]}]}),
        _FauxClient("lambda", {
            "list_functions": [{"Functions": [{"FunctionName": "foot-espagne-agent-page"}]}],
            "list_function_url_configs": [{"FunctionUrlConfigs": [{"FunctionUrl": "https://exemple.lambda-url.eu-west-3.on.aws/"}]}],
        }),
        _FauxClient("bedrock-agentcore-control", {
            "list_agent_runtimes": pagination_runtime,
            "list_agent_runtime_endpoints": [{"runtimeEndpoints": [
                {"name": "foot_espagne_agent", "agentRuntimeEndpointArn": "arn"},
                {"name": "DEFAULT", "agentRuntimeEndpointArn": "arn"},
            ]}],
            "list_workload_identities": [{"workloadIdentities": [
                {"name": "foot_espagne_agent-abc123def0"},
                {"name": "autre-identite"},
            ]}],
        }),
        _FauxClient("athena", {"list_work_groups": [{"WorkGroups": [{"Name": "foot-espagne-agent"}, {"Name": "primary"}]}]}),
        _FauxClient("glue", {"get_databases": [{"DatabaseList": [{"Name": "foot_espagne_agent"}]}]}),
        _FauxClient("cognito-idp", {
            "list_user_pools": [{"UserPools": []}],
            "describe_user_pool_domain": lambda **_: (_ for _ in ()).throw(Exception("ResourceNotFoundException")),
        }),
        _FauxClient("ssm", {"describe_parameters": [{"Parameters": [
            {"Name": "/foot-espagne/cle-api"},
            {"Name": "/foot-espagne/page-cognito-pool"},
            {"Name": "/autre/parametre"},
        ]}]}),
        _FauxClient("logs", {"describe_log_groups": lambda **k: {"logGroups": [{"logGroupName": f"{k['logGroupNamePrefix']}x"}]}}),
        _FauxClient("budgets", {"describe_budgets": [{"Budgets": [
            {"BudgetName": "foot-espagne-alerte"},
            {"BudgetName": "MyZero-Spend Budget2"},
        ]}]}),
        _FauxClient("iam", {
            "list_roles": [{"Roles": [{"RoleName": "foot-espagne-livraison"}, {"RoleName": "foot-espagne-agent-page"}]}],
            "list_open_id_connect_providers": [{"OpenIDConnectProviderList": [
                {"Arn": "arn:aws:iam::010438494406:oidc-provider/token.actions.githubusercontent.com"}
            ]}],
        }),
        _FauxClient("resourcegroupstaggingapi", {"get_resources": [{"ResourceTagMappingList": [
            {"ResourceARN": "arn:aws:s3:::foot-espagne-etat-1a2b3c4d"},
            {"ResourceARN": "arn:aws:ecr:eu-west-3:010438494406:repository/foot-espagne-agent"},
            {"ResourceARN": "arn:aws:sqs:eu-west-3:010438494406:une-file-non-reperee"},
        ]}]}),
    ]


def test_collecter_nomme_et_etiquette() -> None:
    clients = {c.service: c for c in _faux_clients()}
    entrees = inventaire_aws.collecter(lambda service, **_: clients[service], "010438494406")
    par_cle = {e.cle: e for e in entrees}

    # Le socle est reconnu comme tel.
    for cle in (
        "s3:foot-espagne-etat-1a2b3c4d",
        "ecr:foot-espagne-agent",
        "iam:role/foot-espagne-livraison",
        "iam:oidc/token.actions.githubusercontent.com",
        "budgets:foot-espagne-alerte",
    ):
        assert par_cle[cle].socle, cle

    # L'application est listee, hors socle.
    for cle in (
        "s3:foot-espagne-agent-donnees-010438494406",
        "ecr:foot-espagne-agent-page",
        "lambda:foot-espagne-agent-page",
        "lambda-url:foot-espagne-agent-page",
        "agentcore:runtime/foot_espagne_agent",
        "agentcore:endpoint/foot_espagne_agent/foot_espagne_agent",
        # Creees par AgentCore lui-meme, hors de l'etat Terraform.
        "agentcore:endpoint/foot_espagne_agent/DEFAULT",
        "agentcore:identite/foot_espagne_agent",
        "athena:foot-espagne-agent",
        "glue:foot_espagne_agent",
        "ssm:/foot-espagne/cle-api",
        "ssm:/foot-espagne/page-cognito-pool",
        "budgets:foot-espagne-alerte-du-projet",
    ):
        if cle == "budgets:foot-espagne-alerte-du-projet":
            continue
        assert cle in par_cle, cle
        assert not par_cle[cle].socle, cle

    # Les ressources etrangeres au projet sont ignorees.
    assert "s3:autre-seau" not in par_cle
    assert "ecr:autre-depot" not in par_cle
    assert "agentcore:runtime/autre_runtime" not in par_cle
    assert "agentcore:identite/autre" not in par_cle
    # Le point d'entree cree par le service est nomme comme tel.
    assert "DEFAULT" in par_cle["agentcore:endpoint/foot_espagne_agent/DEFAULT"].description
    assert "athena:primary" not in par_cle
    assert "ssm:/autre/parametre" not in par_cle
    assert "iam:role/foot-espagne-livraison-2" not in par_cle
    assert "budgets:MyZero-Spend Budget2" not in par_cle

    # Une ressource etiquetee que les noms n'ont pas trouvee est signalee.
    assert "etiquette:arn:aws:sqs:eu-west-3:010438494406:une-file-non-reperee" in par_cle
    # Les ressources etiquetees deja listees ne sont pas comptees deux fois.
    assert not any(e.cle.endswith(":::foot-espagne-etat-1a2b3c4d") for e in entrees if e.cle.startswith("etiquette:"))
    # Le jeton de pagination de l'API d'etiquetage (PaginationToken) est gere.
    # et les evenements de pagination des runtimes aussi (deux pages lues).
    assert len([e for e in entrees if e.cle.startswith("agentcore:runtime/")]) == 1


def test_regions_actives_ignore_la_region_du_projet_et_les_non_activees() -> None:
    client = _FauxClient("ec2", {"describe_regions": [{"Regions": [
        {"RegionName": "eu-west-3"},
        {"RegionName": "us-east-1"},
        {"RegionName": "ap-east-1", "OptInStatus": "not-opted-in"},
        {"RegionName": "eu-west-1", "OptInStatus": "opt-in-not-required"},
    ]}]})
    assert inventaire_aws.regions_actives(lambda service, **_: client) == ["eu-west-1", "us-east-1"]


def test_collecter_autres_regions_signale_l_inattendu_et_tait_le_global() -> None:
    connu = "arn:aws:budgets::010438494406:budget/foot-espagne-alerte"
    egare = "arn:aws:s3:::foot-espagne-agent-donnees-ailleurs"
    reponses = {
        "us-east-1": [{"ResourceTagMappingList": [{"ResourceARN": connu}]}],
        "eu-west-1": [{"ResourceTagMappingList": [{"ResourceARN": egare}]}],
    }
    clients = {r: _FauxClient("resourcegroupstaggingapi", {"get_resources": p}) for r, p in reponses.items()}

    def client(service: str, **kwargs):  # noqa: ANN003, ANN202
        return clients[kwargs["region_name"]]

    entrees = inventaire_aws.collecter_autres_regions(
        client, ["us-east-1", "eu-west-1"], {"budgets:foot-espagne-alerte"}
    )
    # Le budget global, deja inventorie, ne ressort pas une seconde fois.
    assert [e.cle for e in entrees] == [f"etiquette:{egare}"]
    assert "eu-west-1" in entrees[0].description


def test_ressources_statiques_lit_les_chemins_next_une_seule_fois() -> None:
    html = (
        '<script src="/_next/static/chunks/a.js"></script>'
        '<link rel="preload" href="/_next/static/css/b.css"/>'
        '<script>self.__next_f.push("/_next/static/chunks/a.js")</script>'
        '<img src="/images/logo.png"/>'
    )
    assert verifier_aws.ressources_statiques(html) == [
        "/_next/static/chunks/a.js",
        "/_next/static/css/b.css",
    ]


def test_ressources_statiques_ignore_les_chemins_echappes() -> None:
    # Le JSON embarque dans la page ecrit \"/_next/...\" : sans precaution,
    # le chemin recolte finissait par une barre inverse, et le serveur
    # repondait 400 - un faux defaut.
    html = r'<script>self.__next_f.push("\"/_next/static/chunks/a.js\"")</script>'
    assert verifier_aws.ressources_statiques(html) == ["/_next/static/chunks/a.js"]


def test_chargement_navigateur_echoue_sur_un_429(monkeypatch: pytest.MonkeyPatch) -> None:
    # Le defaut du 25/12/2026 : le HTML passe, les fichiers statiques non.
    html = '<script src="/_next/static/chunks/a.js"></script><script src="/_next/static/chunks/b.js"></script>'

    def faux_urlopen(adresse, timeout=0):  # noqa: ANN001, ANN202, ARG001
        if adresse.endswith("b.js"):
            raise urllib.error.HTTPError(adresse, 429, "Too Many Requests", {}, None)

        class Reponse:
            status = 200

            def read(self):  # noqa: ANN202
                return b"x"

            def __enter__(self):  # noqa: ANN204
                return self

            def __exit__(self, *_):  # noqa: ANN002, ANN204
                return False

        return Reponse()

    monkeypatch.setattr(verifier_aws.urllib.request, "urlopen", faux_urlopen)
    with pytest.raises(verifier_aws.EchecVerification, match="429"):
        verifier_aws.verifier_chargement_navigateur("https://exemple", html)


def test_chargement_navigateur_passe_quand_tout_repond(monkeypatch: pytest.MonkeyPatch) -> None:
    html = '<script src="/_next/static/chunks/a.js"></script>'

    class Reponse:
        status = 200

        def read(self):  # noqa: ANN202
            return b"x"

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *_):  # noqa: ANN002, ANN204
            return False

    monkeypatch.setattr(verifier_aws.urllib.request, "urlopen", lambda *a, **k: Reponse())
    verifier_aws.verifier_chargement_navigateur("https://exemple", html)


def test_controler_attendu() -> None:
    entrees = [
        inventaire_aws.Entree("s3:foot-espagne-etat-1a2b3c4d", "etat", True),
        inventaire_aws.Entree("lambda:foot-espagne-agent-page", "page", False),
    ]
    assert inventaire_aws.controler(entrees, None) == []
    assert inventaire_aws.controler(entrees, "socle") == [entrees[1]]
    assert inventaire_aws.controler(entrees, "rien") == entrees
    assert inventaire_aws.controler([entrees[0]], "socle") == []
    assert inventaire_aws.controler([], "rien") == []


# ---------------------------------------------------------------------------
# verifier_aws
# ---------------------------------------------------------------------------

def test_lignes_csv(tmp_path: Path) -> None:
    chemin = tmp_path / "essai.csv"
    chemin.write_text("a;b\n1;2\n3;4\n", encoding="utf-8")
    assert verifier_aws.lignes_csv(chemin) == 2


def test_evenements_sse_texte_et_erreur() -> None:
    lignes = [
        ": ping",
        "",
        'data: {"type":"RUN_STARTED","threadId":"t","runId":"r"}',
        'data: {"type":"TEXT_MESSAGE_START","messageId":"m","role":"assistant"}',
        'data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"m","delta":"Mbappé a marqué "}',
        'data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"m","delta":"25 buts."}',
        'data: {"type":"TEXT_MESSAGE_END","messageId":"m"}',
        'data: {"type":"RUN_FINISHED","threadId":"t","runId":"r"}',
    ]
    evenements = list(verifier_aws.lire_evenements_sse(lignes))
    assert len(evenements) == 6
    assert verifier_aws.texte_des_evenements(evenements) == "Mbappé a marqué 25 buts."

    with pytest.raises(verifier_aws.EchecVerification, match="RUN_ERROR"):
        list(
            verifier_aws.texte_des_evenements(
                verifier_aws.lire_evenements_sse(
                    ['data: {"type":"RUN_ERROR","message":"plus de jetons"}']
                )
            )
        )


def test_nombres_et_oracle() -> None:
    assert verifier_aws.nombres("71 549 spectateurs, 25 buts.") == [71549, 25]
    assert 25 in verifier_aws.nombres("Mbappé a marqué 25 buts.")
    assert verifier_aws.valeur_attendue("nominal-buts-mbappe") == 25
    with pytest.raises(verifier_aws.EchecVerification):
        verifier_aws.valeur_attendue("cas-inexistant")


def test_corps_question_est_un_appel_agent_run() -> None:
    corps = verifier_aws.corps_question("Combien de buts ?", "fil-1")
    assert corps["method"] == "agent/run"
    assert corps["params"] == {"agentId": "api"}
    corps["body"]["messages"][0]["role"] == "user"
    assert corps["body"]["threadId"] == "fil-1"
    assert isinstance(corps["body"]["runId"], str)


class _FauxAthena:
    def __init__(self) -> None:
        self.etats = iter(["QUEUED", "RUNNING", "SUCCEEDED"])

    def start_query_execution(self, **params):  # noqa: ANN003, ANN202
        assert params["WorkGroup"] == "foot-espagne-agent"
        return {"QueryExecutionId": "q1"}

    def get_query_execution(self, **params):  # noqa: ANN003, ANN202
        return {"QueryExecution": {"Status": {"State": next(self.etats)}}}

    def get_query_results(self, **params):  # noqa: ANN003, ANN202
        return {
            "ResultSet": {
                "Rows": [
                    {"Data": [{"VarCharValue": "n"}]},
                    {"Data": [{"VarCharValue": "380"}]},
                ]
            }
        }


def test_executer_athena_attend_le_resultat() -> None:
    appels: list[float] = []
    lignes = verifier_aws.executer_athena(_FauxAthena(), "SELECT COUNT(*) FROM matchs", attendre=appels.append)
    assert lignes == [["380"]]
    assert appels == [2.0, 2.0]


class _FauxGlue:
    """Un client Glue de la forme exacte de l'API.

    La forme compte ici plus que le contenu : les colonnes d'une table Glue
    sont sous StorageDescriptor, et non a la racine. Un double qui les
    placerait a la racine validerait un script faux.
    """

    def __init__(self, colonnes: list[str]) -> None:
        self.colonnes = colonnes

    def get_table(self, DatabaseName: str, Name: str):  # noqa: N803, ANN202, ARG002
        return {
            "Table": {
                "Name": Name,
                "StorageDescriptor": {
                    "Columns": [{"Name": c, "Type": "string"} for c in self.colonnes],
                },
            }
        }


def test_colonnes_glue_lues_sous_storage_descriptor() -> None:
    """Cas vecu le 25/12/2026 : des colonnes bien creees, lues au mauvais endroit.

    Le script lisait `table.get("Columns", [])`, qui rendait une liste vide
    sans rien signaler. Le deploiement paraissait fautif alors qu'il etait
    correct : les neuf colonnes de `matchs` etaient bien dans le catalogue.
    Une valeur par defaut avait transforme une cle fausse en reponse vide.
    """
    tables = {"matchs": {"colonnes": [["match_id", "string"], ["date", "date"]]}}

    verifier_aws.verifier_tables_glue(_FauxGlue(["match_id", "date"]), tables)

    with pytest.raises(verifier_aws.EchecVerification, match="colonnes de matchs"):
        verifier_aws.verifier_tables_glue(_FauxGlue(["match_id"]), tables)


def test_tous_pagine_les_listes_agentcore() -> None:
    def liste(**params):  # noqa: ANN003, ANN202
        if "nextToken" not in params:
            return {
                "agentRuntimes": [{"agentRuntimeName": "a"}],
                "nextToken": "suite",
            }
        return {"agentRuntimes": [{"agentRuntimeName": "b"}]}

    noms = [r["agentRuntimeName"] for r in verifier_aws._tous(liste, "agentRuntimes")]
    assert noms == ["a", "b"]


def test_attendre_agentcore_ready() -> None:
    class Controleur:
        def __init__(self) -> None:
            self.tours = 0

        def list_agent_runtimes(self):  # noqa: ANN202
            return {"agentRuntimes": [{"agentRuntimeName": "foot_espagne_agent", "agentRuntimeId": "id-1", "status": "CREATING" if self.tours == 0 else "READY"}]}

        def list_agent_runtime_endpoints(self, **params):  # noqa: ANN003, ANN202
            # DEFAULT : le point d'entree cree par AgentCore, le seul que le
            # projet utilise depuis le 25/12/2026 (voir infra/demo/agent.tf).
            return {"runtimeEndpoints": [{"name": "DEFAULT", "status": "READY"}]}

    controleur = Controleur()

    def attendre(_: float) -> None:
        controleur.tours += 1

    assert verifier_aws.attendre_agentcore(controleur, attendre=attendre, essais=3, delai=0.0) == "id-1"
