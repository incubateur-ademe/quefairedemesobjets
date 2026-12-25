"""Review of the CLUSTERING cohortes: 1 groupe per cluster, 1 ligne per acteur and
champs (fields of the parent, parent_id of each acteur, parents to delete). The
whole cluster is applied or refused: lignes are only validated, an acteur is taken
out of the cluster by emptying its parent_id."""

import json

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from data.models.suggestion import SuggestionAction, SuggestionStatut
from django.contrib.auth.models import User
from qfdmo.models.acteur import ActeurStatus, RevisionActeur
from unit_tests.data.models.suggestion_factory import (
    SuggestionCohorteFactory,
    SuggestionGroupeFactory,
    SuggestionUnitaireFactory,
)
from unit_tests.qfdmo.acteur_factory import (
    ActeurFactory,
    ActeurTypeFactory,
    RevisionActeurFactory,
)

API = "/api/suggestions"
AVALIDER = SuggestionStatut.AVALIDER
ATRAITER = SuggestionStatut.ATRAITER
REJETEE = SuggestionStatut.REJETEE

KEEP = "acteur_keep_as_parent"
VERIFY = "acteur_verify_presence_in_revision"
UPDATE = "acteur_update_parent_id"
DELETE = "acteur_delete_as_parent"


@pytest.fixture
def client(client):
    client.force_login(User.objects.create_user(username="admin", is_superuser=True))
    return client


def _parent_id_su(groupe, identifiant, change, valeur, ordre):
    return SuggestionUnitaireFactory(
        suggestion_groupe=groupe,
        suggestion_modele="RevisionActeur",
        acteur_id=identifiant,
        revision_acteur_id=identifiant,
        ordre=ordre,
        raison=f"raison {identifiant}",
        parametres={"change_model_name": change},
        champs=["parent_id"],
        valeurs=[valeur],
    )


@pytest.fixture
def cluster():
    """Cluster « c1 » of parent P1 (kept, renamed): CHILD already its child,
    ORPHAN to attach, MOVED to move from P2, P2 to delete."""
    ActeurTypeFactory(code="commerce")
    parent = RevisionActeurFactory(
        identifiant_unique="P1", nom="parent", statut=ActeurStatus.ACTIF
    )
    old_parent = RevisionActeurFactory(
        identifiant_unique="P2", nom="ancien parent", statut=ActeurStatus.ACTIF
    )
    ActeurFactory(identifiant_unique="CHILD", nom="enfant", ville="laval")
    RevisionActeurFactory(identifiant_unique="CHILD", nom="enfant", parent=parent)
    ActeurFactory(identifiant_unique="ORPHAN", nom="orphelin", ville="laval")
    ActeurFactory(identifiant_unique="MOVED", nom="déplacé", ville="laval")
    RevisionActeurFactory(identifiant_unique="MOVED", parent=old_parent)

    cohorte = SuggestionCohorteFactory(
        identifiant_action="dag_cluster", type_action=SuggestionAction.CLUSTERING
    )
    groupe = SuggestionGroupeFactory(
        suggestion_cohorte=cohorte,
        parent_revision_acteur=parent,
        contexte={
            "title": "📦 Cluster",
            "cluster_id": "c1",
            "parent_id": "P1",
            "exact_match": {"ville": "laval"},
            "cluster_fields_exact": ["ville"],
            "cluster_fields_fuzzy": ["nom"],
            "fuzzy_details": [{"nom": "enfant ~ orphelin"}],
            "distance_in_cluster": 30,
            "acteurs": [
                {"identifiant_unique": i, "ville": "laval"}
                for i in ["P1", "CHILD", "ORPHAN", "MOVED", "P2"]
            ],
        },
        metadata={"2) acteurs": 5, "1) clusters": 1},
    )
    SuggestionUnitaireFactory(
        suggestion_groupe=groupe,
        suggestion_modele="ParentRevisionActeur",
        parent_revision_acteur_id="P1",
        ordre=1,
        raison="parent conservé",
        parametres={"change_model_name": KEEP},
        champs=["nom"],
        valeurs=["nouveau nom"],
    )
    _parent_id_su(groupe, "CHILD", VERIFY, "P1", 2)
    _parent_id_su(groupe, "ORPHAN", UPDATE, "P1", 3)
    _parent_id_su(groupe, "MOVED", UPDATE, "P1", 4)
    SuggestionUnitaireFactory(
        suggestion_groupe=groupe,
        suggestion_modele="ParentRevisionActeur",
        parent_revision_acteur_id="P2",
        ordre=5,
        raison="ancien parent",
        parametres={"change_model_name": DELETE},
        champs=[],
        valeurs=[],
    )
    return cohorte, groupe


def key(groupe, identifiant, champs="parent_id"):
    return f"{groupe.id}:{identifiant}:{champs}"


def all_keys(groupe):
    return [
        key(groupe, "P1", "nom"),
        key(groupe, "CHILD"),
        key(groupe, "MOVED"),
        key(groupe, "ORPHAN"),
        key(groupe, "P2", ""),
    ]


def get(client, path, **params):
    response = client.get(f"{API}{path}", params)
    return response.status_code, response.json()


def post(client, path, payload):
    response = client.post(
        f"{API}{path}", json.dumps(payload), content_type="application/json"
    )
    return response.status_code, response.json()


def put(client, path, payload):
    response = client.put(
        f"{API}{path}", json.dumps(payload), content_type="application/json"
    )
    return response.status_code, response.json()


def decide(client, groupe, action, *cles):
    return post(
        client,
        f"/groupes/{groupe.id}/lignes/decision",
        {"cles": list(cles), "action": action},
    )


def propose(client, groupe, modele, cle, valeurs, **extra):
    return put(
        client,
        f"/groupes/{groupe.id}/propositions",
        {
            "suggestion_modele": modele,
            "champs": list(valeurs),
            "valeurs": valeurs,
            "cle": cle,
            **extra,
        },
    )


def lignes_by_key(body):
    return {ligne["key"]: ligne for ligne in body["lignes"]}


def su_valeurs(groupe, identifiant):
    return groupe.suggestion_unitaires.get(revision_acteur_id=identifiant).valeurs


@pytest.mark.django_db
class TestCohortes:
    def test_listed_and_filterable(self, client, cluster):
        cohorte, _ = cluster
        _, body = get(client, "/cohortes", type_action="CLUSTERING")

        assert [item["id"] for item in body["items"]] == [cohorte.id]

    def test_policy(self, client, cluster):
        cohorte, _ = cluster
        status, body = get(client, f"/cohortes/{cohorte.id}")

        assert status == 200
        policy = body["policy"]
        assert policy["cluster"]
        assert policy["lignes_by_acteur"]
        assert not policy["can_reject_line"]
        assert policy["can_reject_group"]
        assert not policy["colonne_acteur"]
        assert policy["colonne_parent"]
        assert policy["tabs"] == ["localisation"]


@pytest.mark.django_db
class TestSerialization:
    def test_acteur_relations_not_read(self, client, cluster):
        """A cluster reads no field of SuggestionSourceModel: no query per acteur
        for its relations (labels, services, propositions…)"""
        cohorte, _ = cluster
        with CaptureQueriesContext(connection) as queries:
            get(client, f"/cohortes/{cohorte.id}/groupes", afficher="tout")
        tables = " ".join(query["sql"] for query in queries.captured_queries)
        for table in [
            "qfdmo_labelqualite",
            "qfdmo_acteurservice",
            "qfdmo_propositionservice",
            "qfdmo_revisionpropositionservice",
            "qfdmo_perimetreadomicile",
        ]:
            assert table not in tables

    def test_groupe(self, client, cluster):
        cohorte, groupe = cluster
        status, body = get(client, f"/cohortes/{cohorte.id}/groupes", afficher="tout")

        assert status == 200
        (item,) = body["items"]
        assert item["libelle"] == "📦 Cluster · c1"
        assert item["acteur"]["identifiant_unique"] == "P1"
        assert item["acteur"]["nom"] == "parent"
        assert item["parent"]["nb_enfants"] == 1
        assert item["cluster"] == {
            "title": "📦 Cluster",
            "cluster_id": "c1",
            "parent_id": "P1",
            "exact_match": {"ville": "laval"},
            "champs_exact": ["ville"],
            "champs_fuzzy": ["nom"],
            "metadata": {"1) clusters": 1, "2) acteurs": 5},
            "fuzzy_details": [{"nom": "enfant ~ orphelin"}],
            "distance": 30,
        }
        # By section (parent, acteurs, parent to delete), the acteurs by tag
        # (kept, changing cluster, added)
        assert [ligne["key"] for ligne in item["lignes"]] == all_keys(groupe)
        assert list(item["cluster"]["metadata"]) == ["1) clusters", "2) acteurs"]
        assert item["lignes_total"] == 5
        assert not item["capacites"]["reporter_correction"]
        assert not item["capacites"]["reporter_parent"]

    @pytest.mark.parametrize("distance", [0, None])
    def test_distance_not_used(self, client, cluster, distance):
        cohorte, groupe = cluster
        groupe.contexte["distance_in_cluster"] = distance
        groupe.save()
        _, body = get(client, f"/cohortes/{cohorte.id}/groupes", afficher="tout")
        assert body["items"][0]["cluster"]["distance"] is None

    def test_lignes(self, client, cluster):
        cohorte, groupe = cluster
        _, body = get(client, f"/cohortes/{cohorte.id}/groupes", afficher="tout")
        lignes = lignes_by_key(body["items"][0])

        parent = lignes[key(groupe, "P1", "nom")]
        assert parent["target"]["role"]["label"] == "1️⃣ Parent conservé"
        assert parent["target"]["role"]["section"] == "parent"
        assert parent["target"]["role"]["tag"] is None
        assert parent["parent"] == {
            "actuel": {"nom": "parent"},
            "propose": {"nom": "nouveau nom"},
            "etat": "valeur",
        }
        assert parent["correction"]["propose"] is None
        assert parent["capacites"]["corriger_parent"]
        assert not parent["capacites"]["corriger_correction"]
        assert not parent["capacites"]["detacher"]

        child = lignes[key(groupe, "CHILD")]
        assert child["target"]["nom"] == "enfant"
        assert child["target"]["role"]["code"] == VERIFY
        assert child["target"]["role"]["raison"] == "raison CHILD"
        assert child["target"]["role"]["section"] == "enfants"
        assert child["target"]["role"]["tag"] == "kept"
        # No line of identifiers under the acteur
        assert child["target"]["identifiants"] == []
        assert lignes[key(groupe, "MOVED")]["target"]["role"]["tag"] == "changing"
        assert lignes[key(groupe, "ORPHAN")]["target"]["role"]["tag"] == "added"
        assert child["correction"] == {
            "actuel": {"parent_id": "P1"},
            "propose": {"parent_id": "P1"},
            "etat": "valeur",
        }
        assert child["parent"] is None
        assert child["capacites"]["corriger_correction"]
        assert child["capacites"]["detacher"]
        assert child["capacites"]["valider"]
        assert not child["capacites"]["refuser"]

        # No correction yet: no current parent
        orphan = lignes[key(groupe, "ORPHAN")]
        assert orphan["correction"]["actuel"] == {"parent_id": ""}

        deleted = lignes[key(groupe, "P2", "")]
        assert deleted["champs"] == []
        assert deleted["target"]["role"]["code"] == DELETE
        assert deleted["target"]["role"]["section"] == "suppression"
        assert deleted["target"]["role"]["tag"] == "removed"
        assert deleted["target"]["nom"] == "ancien parent"
        assert not deleted["capacites"]["corriger_parent"]

        for ligne in lignes.values():
            for capacity in (
                "reporter_correction",
                "reporter_parent",
                "restore_correction",
                "empty_correction",
                "supprimer_correction",
                "supprimer_parent",
            ):
                assert not ligne["capacites"][capacity]

    def test_new_parent(self, client):
        """Parent to create: no current values, its name suggested by the DAG."""
        cohorte = SuggestionCohorteFactory(type_action=SuggestionAction.CLUSTERING)
        groupe = SuggestionGroupeFactory(
            suggestion_cohorte=cohorte, parent_revision_acteur_id="NEW"
        )
        SuggestionUnitaireFactory(
            suggestion_groupe=groupe,
            suggestion_modele="ParentRevisionActeur",
            parent_revision_acteur_id="NEW",
            ordre=1,
            parametres={"change_model_name": "acteur_create_as_parent"},
            champs=["nom"],
            valeurs=["nouveau parent"],
        )

        _, body = get(client, f"/cohortes/{cohorte.id}/groupes", afficher="tout")

        (item,) = body["items"]
        assert item["acteur"]["nom"] == "nouveau parent"
        assert item["parent"] is None
        (ligne,) = item["lignes"]
        assert ligne["target"]["nom"] == "nouveau parent"
        assert ligne["parent"]["actuel"] is None
        assert ligne["parent"]["propose"] == {"nom": "nouveau parent"}

    def test_lignes_view_and_stats(self, client, cluster):
        cohorte, groupe = cluster
        status, body = get(client, f"/cohortes/{cohorte.id}/lignes", afficher="tout")

        assert status == 200
        assert body["total"] == 5
        assert {item["key"] for item in body["items"]} == set(all_keys(groupe))

        _, stats = get(client, f"/cohortes/{cohorte.id}/stats", vue="lignes")
        assert stats["compteurs"]["AVALIDER"] == 5
        assert stats["totaux_vues"] == {"groupes": 1, "lignes": 5}
        assert {tuple(t["champs"]): t["count"] for t in stats["tuples"]} == {
            ("nom",): 1,
            ("parent_id",): 3,
            (): 1,
        }

    def test_tuple_of_the_parents_to_delete(self, client, cluster):
        cohorte, groupe = cluster
        _, body = get(
            client, f"/cohortes/{cohorte.id}/lignes", afficher="tout", tuples="-"
        )

        assert [item["key"] for item in body["items"]] == [key(groupe, "P2", "")]

    def test_filters(self, client, cluster):
        cohorte, _ = cluster
        filtre = {
            "op": "and",
            "conditions": [
                {"field": "contexte.cluster_id", "operator": "eq", "value": "c1"},
                {"field": "ligne.champ", "operator": "eq", "value": "parent_id"},
            ],
        }
        _, body = get(
            client,
            f"/cohortes/{cohorte.id}/lignes",
            afficher="tout",
            filtre=json.dumps(filtre),
        )

        assert body["total"] == 3

    def test_detail_map(self, client, cluster):
        _, groupe = cluster
        status, body = get(client, f"/groupes/{groupe.id}")

        assert status == 200
        localisation = body["localisation"]
        assert localisation["points"] == []
        kinds = {
            point["identifiant_unique"]: point["kind"]
            for point in localisation["cluster_points"]
        }
        assert kinds["CHILD"] == "enfant"
        assert kinds["ORPHAN"] == "rattache"
        assert kinds["P2"] == "supprime"
        (parent,) = [p for p in localisation["cluster_points"] if p["draggable"]]
        assert parent["kind"] == "parent"
        assert parent["identifiant_unique"] == "P1"


@pytest.mark.django_db
class TestDecisions:
    def test_validate_one_acteur(self, client, cluster):
        _, groupe = cluster
        status, body = decide(client, groupe, "validate", key(groupe, "ORPHAN"))

        assert status == 200
        statuts = {k: ligne["statut"] for k, ligne in lignes_by_key(body).items()}
        # The parent_id ligne of the other acteurs stays to validate
        assert statuts[key(groupe, "ORPHAN")] == ATRAITER
        assert statuts[key(groupe, "CHILD")] == AVALIDER
        assert statuts[key(groupe, "MOVED")] == AVALIDER
        assert body["statut"] == AVALIDER

    def test_groupe_validated_with_its_last_ligne(self, client, cluster):
        _, groupe = cluster
        *first, last = all_keys(groupe)
        decide(client, groupe, "validate", *first)

        _, body = decide(client, groupe, "validate", last)

        assert body["statut"] == ATRAITER

    def test_resubmit_one_acteur(self, client, cluster):
        _, groupe = cluster
        decide(client, groupe, "validate", key(groupe, "ORPHAN"), key(groupe, "CHILD"))

        _, body = decide(client, groupe, "resubmit", key(groupe, "ORPHAN"))

        statuts = {k: ligne["statut"] for k, ligne in lignes_by_key(body).items()}
        assert statuts[key(groupe, "ORPHAN")] == AVALIDER
        assert statuts[key(groupe, "CHILD")] == ATRAITER

    def test_a_ligne_is_never_refused_alone(self, client, cluster):
        _, groupe = cluster
        status, _ = decide(client, groupe, "reject", key(groupe, "ORPHAN"))

        assert status == 422

    def test_lignes_designated_by_their_key(self, client, cluster):
        _, groupe = cluster
        status, _ = post(
            client,
            f"/groupes/{groupe.id}/lignes/decision",
            {"champs": [["parent_id"]], "action": "validate"},
        )

        assert status == 422

    def test_reject_and_reopen_the_cluster(self, client, cluster):
        _, groupe = cluster
        status, body = post(
            client, f"/groupes/{groupe.id}/decision", {"action": "reject"}
        )
        assert status == 200
        assert body["statut"] == REJETEE
        ligne = lignes_by_key(body)[key(groupe, "ORPHAN")]
        assert ligne["capacites"]["remettre_groupe_a_valider"]

        _, body = decide(client, groupe, "resubmit", key(groupe, "ORPHAN"))

        assert body["statut"] == AVALIDER

    def test_conflict(self, client, cluster):
        _, groupe = cluster
        status, body = post(
            client,
            f"/groupes/{groupe.id}/decision",
            {"action": "validate", "expected_modifie_le": "2000-01-01T00:00:00Z"},
        )

        assert status == 409
        assert body["current"]["id"] == groupe.id


@pytest.mark.django_db
class TestPropositions:
    def test_edit_a_field_of_the_parent(self, client, cluster):
        _, groupe = cluster
        status, body = propose(
            client,
            groupe,
            "ParentRevisionActeur",
            key(groupe, "P1", "nom"),
            {"nom": "autre nom"},
        )

        assert status == 200
        ligne = lignes_by_key(body)[key(groupe, "P1", "nom")]
        assert ligne["parent"]["propose"] == {"nom": "autre nom"}

    def test_invalid_code_is_refused(self, client, cluster):
        _, groupe = cluster
        SuggestionUnitaireFactory(
            suggestion_groupe=groupe,
            suggestion_modele="ParentRevisionActeur",
            parent_revision_acteur_id="P1",
            ordre=1,
            parametres={"change_model_name": KEEP},
            champs=["acteur_type"],
            valeurs=["commerce"],
        )

        status, body = propose(
            client,
            groupe,
            "ParentRevisionActeur",
            key(groupe, "P1", "acteur_type"),
            {"acteur_type": "inconnu"},
        )

        assert status == 422
        assert body["errors"]["acteur_type"]

    def test_attach_to_an_unknown_parent(self, client, cluster):
        _, groupe = cluster
        status, body = propose(
            client,
            groupe,
            "RevisionActeur",
            key(groupe, "ORPHAN"),
            {"parent_id": "UNKNOWN"},
        )

        assert status == 422
        assert body["errors"] == {"parent_id": ["Parent UNKNOWN inexistant"]}

    def test_detach(self, client, cluster):
        _, groupe = cluster
        status, body = propose(
            client, groupe, "RevisionActeur", key(groupe, "CHILD"), {"parent_id": ""}
        )

        assert status == 200
        assert su_valeurs(groupe, "CHILD") == [""]
        # Only this acteur
        assert su_valeurs(groupe, "ORPHAN") == ["P1"]
        assert not lignes_by_key(body)[key(groupe, "CHILD")]["capacites"]["detacher"]

    def test_designated_by_its_key(self, client, cluster):
        _, groupe = cluster
        status, _ = put(
            client,
            f"/groupes/{groupe.id}/propositions",
            {
                "suggestion_modele": "RevisionActeur",
                "champs": ["parent_id"],
                "valeurs": {"parent_id": ""},
            },
        )

        assert status == 422

    def test_not_editable_once_validated(self, client, cluster):
        _, groupe = cluster
        decide(client, groupe, "validate", key(groupe, "CHILD"))

        status, _ = propose(
            client, groupe, "RevisionActeur", key(groupe, "CHILD"), {"parent_id": ""}
        )

        assert status == 409
        assert su_valeurs(groupe, "CHILD") == ["P1"]

    def test_drag_the_parent(self, client, cluster):
        _, groupe = cluster
        status, body = put(
            client,
            f"/groupes/{groupe.id}/propositions",
            {
                "suggestion_modele": "ParentRevisionActeur",
                "champs": ["latitude", "longitude"],
                "valeurs": {"latitude": "48.1", "longitude": "-0.7"},
            },
        )

        assert status == 200
        ligne = lignes_by_key(body)[key(groupe, "P1", "latitude,longitude")]
        assert ligne["parent"]["propose"] == {"latitude": "48.1", "longitude": "-0.7"}
        su = groupe.suggestion_unitaires.get(champs=["latitude", "longitude"])
        assert su.parametres == {"change_model_name": KEEP}

        # Moved again: the ligne exists now, designated by its key
        status, _ = put(
            client,
            f"/groupes/{groupe.id}/propositions",
            {
                "suggestion_modele": "ParentRevisionActeur",
                "champs": ["latitude", "longitude"],
                "valeurs": {"latitude": "48.2", "longitude": "-0.8"},
                "cle": key(groupe, "P1", "latitude,longitude"),
            },
        )
        assert status == 200
        su.refresh_from_db()
        assert su.valeurs == ["48.2", "-0.8"]

    def test_drag_the_parent_designated_by_its_key(self, client, cluster):
        """The map sends the key of the (latitude, longitude) ligne of the parent,
        which may not exist yet."""
        _, groupe = cluster
        status, _ = put(
            client,
            f"/groupes/{groupe.id}/propositions",
            {
                "suggestion_modele": "ParentRevisionActeur",
                "champs": ["latitude", "longitude"],
                "valeurs": {"latitude": "48.1", "longitude": "-0.7"},
                "cle": key(groupe, "P1", "latitude,longitude"),
            },
        )

        assert status == 200
        su = groupe.suggestion_unitaires.get(champs=["latitude", "longitude"])
        assert su.valeurs == ["48.1", "-0.7"]

    def test_nothing_to_report(self, client, cluster):
        _, groupe = cluster
        status, _ = post(
            client, f"/groupes/{groupe.id}/report", {"target": "correction"}
        )

        assert status == 409


@pytest.mark.django_db
class TestMassActions:
    def test_preview_lignes(self, client, cluster):
        cohorte, groupe = cluster
        status, body = post(
            client,
            f"/cohortes/{cohorte.id}/actions/apercu",
            {
                "vue": "lignes",
                "selection": {
                    "mode": "ids",
                    "ids": [key(groupe, "CHILD"), key(groupe, "ORPHAN")],
                },
            },
        )

        assert status == 200
        compteurs = body["compteurs"]
        assert compteurs["validate"] == 2
        assert compteurs["reject"] == 0
        assert compteurs["report_correction"] == 0
        assert compteurs["report_parent"] == 0
        assert compteurs["restore_correction"] == 0

    def test_validate_lignes_then_the_cluster(self, client, cluster):
        cohorte, groupe = cluster
        status, body = post(
            client,
            f"/cohortes/{cohorte.id}/actions",
            {
                "vue": "lignes",
                "selection": {"mode": "ids", "ids": [key(groupe, "ORPHAN")]},
                "action": "validate",
            },
        )
        assert status == 200
        assert body["affected"] == 1
        groupe.refresh_from_db()
        assert groupe.statut == AVALIDER
        assert groupe.suggestion_unitaires.get(revision_acteur_id="CHILD").statut == (
            AVALIDER
        )

        post(
            client,
            f"/cohortes/{cohorte.id}/actions",
            {
                "vue": "lignes",
                "selection": {
                    "mode": "filtre",
                    "filtre": None,
                    "tuples": [],
                    "afficher": "avalider",
                    "exclus": [],
                },
                "action": "validate",
            },
        )
        groupe.refresh_from_db()
        assert groupe.statut == ATRAITER

    def test_reject_lignes_is_refused(self, client, cluster):
        cohorte, groupe = cluster
        status, _ = post(
            client,
            f"/cohortes/{cohorte.id}/actions",
            {
                "vue": "lignes",
                "selection": {"mode": "ids", "ids": [key(groupe, "ORPHAN")]},
                "action": "reject",
            },
        )

        assert status == 422

    def test_reject_and_resubmit_groupes(self, client, cluster):
        cohorte, groupe = cluster
        selection = {"vue": "groupes", "selection": {"mode": "ids", "ids": [groupe.id]}}

        _, body = post(
            client, f"/cohortes/{cohorte.id}/actions", {**selection, "action": "reject"}
        )
        assert body["affected"] == 1
        groupe.refresh_from_db()
        assert groupe.statut == REJETEE

        post(
            client,
            f"/cohortes/{cohorte.id}/actions",
            {**selection, "action": "resubmit"},
        )
        groupe.refresh_from_db()
        assert groupe.statut == AVALIDER


@pytest.mark.django_db
def test_apply_the_reviewed_cluster(client, cluster):
    """Reviewed in the screen (an acteur detached, the parent renamed), then
    applied like the admin does."""
    _, groupe = cluster
    propose(client, groupe, "RevisionActeur", key(groupe, "CHILD"), {"parent_id": ""})
    propose(
        client,
        groupe,
        "ParentRevisionActeur",
        key(groupe, "P1", "nom"),
        {"nom": "parent revu"},
    )
    post(client, f"/groupes/{groupe.id}/decision", {"action": "validate"})
    groupe.refresh_from_db()
    assert groupe.statut == ATRAITER

    groupe.apply()

    assert RevisionActeur.objects.get(pk="P1").nom == "parent revu"
    assert RevisionActeur.objects.get(pk="ORPHAN").parent_id == "P1"
    assert RevisionActeur.objects.get(pk="MOVED").parent_id == "P1"
    assert RevisionActeur.objects.get(pk="CHILD").parent_id is None
    assert not RevisionActeur.objects.filter(pk="P2").exists()
