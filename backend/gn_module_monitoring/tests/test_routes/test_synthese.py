from datetime import datetime

import pytest

from flask import url_for
from sqlalchemy import func, select

from pypnusershub.tests.utils import set_logged_user_cookie
from geonature.core.gn_synthese.models import Synthese
from geonature.utils.env import db
from gn_module_monitoring.config.repositories import get_config
from gn_module_monitoring.monitoring.models import (
    TMonitoringModules,
    TMonitoringVisits,
    TMonitoringObservations,
)
from gn_module_monitoring.tests.fixtures.monitoring_modules import install_monitoring_module

from apptax.taxonomie.models import BibListes
from pypnusershub.db.models import UserList


@pytest.fixture
def module_test_synthese(types_site, users):
    install_monitoring_module("test", types_site, users)
    module_test = db.session.execute(
        select(TMonitoringModules).where(TMonitoringModules.module_code == "test")
    ).scalar_one_or_none()

    with db.session.begin_nested():
        module_test.id_list_taxonomy = db.session.scalar(select(BibListes.id_liste).limit(1))
        module_test.id_list_observer = db.session.scalar(select(UserList.id_liste).limit(1))
        module_test.taxonomy_display_field_name = "nom_vern,lb_nom"
        module_test.b_synthese = True
        db.session.add(module_test)

    return module_test


@pytest.fixture
def observation_data(sites, datasets, module_test_synthese, users):
    visit_date_min = datetime.strptime("2025-01-01", "%Y-%m-%d").date()
    dataset = datasets["orphan_dataset"]

    db_observations = []
    for site in sites.values():
        visit = TMonitoringVisits(
            id_base_site=site.id_base_site,
            id_module=module_test_synthese.id_module,
            id_dataset=dataset.id_dataset,
            visit_date_min=visit_date_min,
            observers=[users["admin_user"]],
        )
        with db.session.begin_nested():
            db.session.add(visit)
        observation = TMonitoringObservations(
            id_base_visit=visit.id_base_visit,
            cd_nom=103536,  # Illecebrum verticillatum
            id_digitiser=users["admin_user"].id_role,
        )
        db_observations.append(observation)

    with db.session.begin_nested():
        db.session.add_all(db_observations)

    # On simule l'enregistrement synthese créé lors de la création de
    # l'observation (la route ne l'appelle que sur POST/PATCH).
    from gn_module_monitoring.monitoring.object_utils import process_synthese_object

    for obs in db_observations:
        process_synthese_object(
            "test",
            "observation",
            obs.id_observation,
            {**get_config("test", force=True), "synthese": True},
        )

    db.session.flush()
    return db_observations


@pytest.mark.usefixtures("client_class", "observation_data")
class TestSynthesePostPatchRoute:
    def test_post_observation(self, observation_data, sites, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        visit = observation_data[0].visit

        data = {
            "id_base_visit": visit.id_base_visit,
            "id_digitiser": users["admin_user"].id_role,
            "cd_nom": 114114,
        }

        r = self.client.post(
            url_for(
                "monitorings.api.post_observation",
                module_code="test",
            ),
            json=data,
        )
        assert r.status_code == 200
        # process_synthese_object a été exécuté : un enregistrement a été créé
        created_observation = db.session.get(TMonitoringObservations, r.json["id_observation"])

        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == created_observation.uuid_observation)
        )
        assert synthese is not None
        assert synthese.entity_source_pk_value == str(created_observation.id_observation)
        assert synthese.cd_nom == data["cd_nom"]

    def test_patch_observation(self, observation_data, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        observation = observation_data[0]

        synthese_avant = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )

        data = {"cd_nom": 85740, "comments": "Modification du commentaire"}

        r = self.client.patch(
            url_for(
                "monitorings.api.patch_observation",
                module_code="test",
                _id=observation.id_observation,
            ),
            json=data,
        )
        assert r.status_code == 200
        assert r.json["cd_nom"] == data["cd_nom"]
        db.session.expire_all()
        # process_synthese_object a été exécuté : l'enregistrement existant a
        # été mis à jour (aucun doublon créé)
        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert synthese is not None
        assert synthese.id_synthese == synthese_avant.id_synthese
        assert synthese.comment_description == data["comments"]
        assert synthese.cd_nom == data["cd_nom"]
        assert (
            db.session.scalar(
                select(func.count(Synthese.id_synthese)).where(
                    Synthese.unique_id_sinp == observation.uuid_observation
                )
            )
            == 1
        )

    def test_delete_observation(self, observation_data, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        observation = observation_data[-1]

        r = self.client.delete(
            url_for(
                "monitorings.api.delete_observation",
                _id=observation.id_observation,
                module_code="test",
            )
        )
        assert r.status_code == 200

        # process_synthese_object a été exécuté : l'enregistrement existant a
        # été supprimé
        db.session.expire_all()
        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert synthese is None

    def test_patch_visit(self, observation_data, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        observation = observation_data[0]
        visit = observation.visit
        synthese_avant = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        data = {
            "id_base_site": visit.id_base_site,
            "id_module": visit.id_module,
            "id_dataset": visit.id_dataset,
            "visit_date_min": "2026-01-01",
            "comments": "Modification du commentaire",
        }

        r = self.client.patch(
            url_for(
                "monitorings.api.patch_visit",
                module_code="test",
                _id=observation.id_base_visit,
            ),
            json=data,
        )
        assert r.status_code == 200
        assert r.json["comments"] == data["comments"]
        db.session.expire_all()
        # process_synthese_object a été exécuté : l'enregistrement existant a
        # été mis à jour (aucun doublon créé)
        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert synthese is not None
        assert synthese.id_synthese == synthese_avant.id_synthese
        assert synthese.comment_context == data["comments"]

    def test_patch_site(self, observation_data, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        _id_site = observation_data[0].visit.id_base_site
        observation = observation_data[0]
        synthese_avant = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        update_data = {
            "base_site_name": "Updated",
            "geom": {"type": "Point", "coordinates": [45, 3]},
        }
        response = self.client.patch(
            url_for("monitorings.api.patch_site", module_code="test", _id=_id_site),
            data=update_data,
        )
        assert response.status_code == 201

        obj_created = response.json

        assert obj_created["base_site_name"] == update_data["base_site_name"]
        db.session.expire_all()
        # process_synthese_object a été exécuté : l'enregistrement existant a
        # été mis à jour (aucun doublon créé)
        assert (
            db.session.scalar(
                select(func.ST_X(Synthese.the_geom_4326)).where(
                    Synthese.id_synthese == synthese_avant.id_synthese
                )
            )
            == 45
        )
