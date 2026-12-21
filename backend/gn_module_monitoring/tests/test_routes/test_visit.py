from datetime import datetime

from gn_module_monitoring.tests.fixtures.monitoring_modules import install_monitoring_module
import pytest

from flask import current_app, url_for

from pypnusershub.tests.utils import set_logged_user_cookie
from geonature.utils.env import db, BACKEND_DIR
from gn_module_monitoring.monitoring.models import TMonitoringModules, TMonitoringVisits
from sqlalchemy import select

from apptax.taxonomie.models import BibListes
from pypnusershub.db.models import UserList


@pytest.fixture
def module_test_visit(types_site, users):
    install_monitoring_module("test", types_site, users)
    module_test = db.session.execute(
        select(TMonitoringModules).where(TMonitoringModules.module_code == "test")
    ).scalar_one_or_none()

    with db.session.begin_nested():
        module_test.id_list_taxonomy = db.session.scalar(select(BibListes.id_liste).limit(1))
        module_test.id_list_observer = db.session.scalar(select(UserList.id_liste).limit(1))
        module_test.taxonomy_display_field_name = "nom_vern,lb_nom"
        db.session.add(module_test)

    return module_test


@pytest.fixture
def visits_routes(sites, datasets, module_test_visit):
    visit_date_min = datetime.strptime("2025-01-01", "%Y-%m-%d").date()
    dataset = datasets["orphan_dataset"]
    db_visits = []
    for site in sites.values():
        db_visits.append(
            TMonitoringVisits(
                id_base_site=site.id_base_site,
                id_module=module_test_visit.id_module,
                id_dataset=dataset.id_dataset,
                visit_date_min=visit_date_min,
            )
        )
    with db.session.begin_nested():
        db.session.add_all(db_visits)
    db.session.flush()
    return db_visits


@pytest.mark.usefixtures("client_class", "visits_routes")
class TestVisits:

    def test_get_visits(self, visits_routes, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        r = self.client.get(
            url_for(
                "monitorings.api.get_visits",
            )
        )

        expected_visits = {visit.id_base_visit for visit in visits_routes}
        current_visits = {visit["id_base_visit"] for visit in r.json["items"]}
        assert expected_visits.issubset(current_visits)
        assert all(visit["module"] is not None for visit in r.json["items"])

    def test_get_visits_with_site(self, visits_routes, sites, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        site = list(sites.values())[0]

        r = self.client.get(
            url_for(
                "monitorings.api.get_visits",
                id_base_site=site.id_base_site,
            )
        )

        expected_visits = {
            visit.id_base_visit
            for visit in visits_routes
            if visit.id_base_site == site.id_base_site
        }
        current_visits = {visit["id_base_visit"] for visit in r.json["items"]}

        assert expected_visits.issubset(current_visits)

    @pytest.mark.parametrize("filter_value", ["admin", "bob"])
    def test_get_visits_filter_by_observers(
        self, sites, datasets, module_test_visit, users, filter_value
    ):
        set_logged_user_cookie(self.client, users["admin_user"])
        site = list(sites.values())[0]
        visits = []
        visit_date_min = datetime.strptime("2025-01-01", "%Y-%m-%d").date()
        with db.session.begin_nested():
            for observer in (users["admin_user"], users["user"]):
                visit = TMonitoringVisits(
                    id_base_site=site.id_base_site,
                    id_module=module_test_visit.id_module,
                    id_dataset=datasets["orphan_dataset"].id_dataset,
                    visit_date_min=visit_date_min,
                    observers=[observer],
                )
                db.session.add(visit)
                visits.append(visit)
            visit_multiple_observers = TMonitoringVisits(
                id_base_site=site.id_base_site,
                id_module=module_test_visit.id_module,
                id_dataset=datasets["orphan_dataset"].id_dataset,
                visit_date_min=visit_date_min,
                observers=[users["admin_user"], users["user"]],
            )
            db.session.add(visit_multiple_observers)
            visits.append(visit_multiple_observers)
            visit_without_observers = TMonitoringVisits(
                id_base_site=site.id_base_site,
                id_module=module_test_visit.id_module,
                id_dataset=datasets["orphan_dataset"].id_dataset,
                visit_date_min=visit_date_min,
            )
            db.session.add(visit_without_observers)
            visits.append(visit_without_observers)

        r = self.client.get(
            url_for(
                "monitorings.api.get_visits",
                module_code="test",
                id_base_site=site.id_base_site,
                observers=filter_value,
            )
        )
        assert len(r.json["items"]) == 2

    @pytest.mark.parametrize("dir", ["asc", "desc"])
    def test_get_visits_ordering_by_observers(
        self, sites, datasets, module_test_visit, users, dir
    ):
        set_logged_user_cookie(self.client, users["admin_user"])
        site = list(sites.values())[0]
        visits = []
        visit_date_min = datetime.strptime("2025-01-01", "%Y-%m-%d").date()
        with db.session.begin_nested():
            for observer in (users["admin_user"], users["user"]):
                visit = TMonitoringVisits(
                    id_base_site=site.id_base_site,
                    id_module=module_test_visit.id_module,
                    id_dataset=datasets["orphan_dataset"].id_dataset,
                    visit_date_min=visit_date_min,
                    observers=[observer],
                )
                db.session.add(visit)
                visits.append(visit)
            visit_without_observers = TMonitoringVisits(
                id_base_site=site.id_base_site,
                id_module=module_test_visit.id_module,
                id_dataset=datasets["orphan_dataset"].id_dataset,
                visit_date_min=visit_date_min,
            )
            db.session.add(visit_without_observers)
            visits.append(visit_without_observers)

        observer_by_id = {
            visit.id_base_visit: (visit.observers[0].nom_complet if visit.observers else None)
            for visit in visits
        }
        r = self.client.get(
            url_for(
                "monitorings.api.get_visits",
                module_code="test",
                id_base_site=site.id_base_site,
                sort="observers",
                sort_dir=dir,
                limit=20,
            )
        )
        ordered = [
            observer_by_id[visit["id_base_visit"]]
            for visit in r.json["items"]
            if visit["id_base_visit"] in observer_by_id
        ]
        assert len(ordered) == 3
        expected = (
            [users["admin_user"].nom_complet, users["user"].nom_complet, None]
            if dir == "asc"
            else [users["user"].nom_complet, users["admin_user"].nom_complet, None]
        )
        assert ordered == expected

    @pytest.mark.parametrize("dir", ["asc", "desc"])
    def test_get_visits_ordering_by_specific_property_empty_values_last(
        self, sites, datasets, module_test_visit, users, dir
    ):
        """Le tri sur une propriété spécifique est appliqué et les valeurs vides
        (NULL, chaîne vide, blancs, clé absente) sont triées en dernier"""
        set_logged_user_cookie(self.client, users["admin_user"])
        site = list(sites.values())[0]
        visit_date_min = datetime.strptime("2025-01-01", "%Y-%m-%d").date()
        visits = []
        with db.session.begin_nested():
            for data in [
                {"meteo": None},
                {"meteo": "Nuageux"},
                {"meteo": ""},
                {"meteo": "Beau"},
                {"meteo": " "},
                {},
            ]:
                visit = TMonitoringVisits(
                    id_base_site=site.id_base_site,
                    id_module=module_test_visit.id_module,
                    id_dataset=datasets["orphan_dataset"].id_dataset,
                    visit_date_min=visit_date_min,
                    data=data,
                )
                db.session.add(visit)
                visits.append(visit)
        # Les propriétés spécifiques ne sont pas renvoyées par la liste :
        # on retrouve la météo de chaque visite à partir de son identifiant
        meteo_by_id = {visit.id_base_visit: visit.data.get("meteo") for visit in visits}

        r = self.client.get(
            url_for(
                "monitorings.api.get_visits",
                module_code="test",
                id_base_site=site.id_base_site,
                sort="meteo",
                sort_dir=dir,
                limit=20,
            )
        )
        assert r.status_code == 200
        meteos = [
            meteo_by_id[visit["id_base_visit"]]
            for visit in r.json["items"]
            if visit["id_base_visit"] in meteo_by_id
        ]
        assert len(meteos) == 6
        expected_meteos = ["Beau", "Nuageux"] if dir == "asc" else ["Nuageux", "Beau"]
        assert meteos[:2] == expected_meteos
        assert all(not (meteo or "").strip() for meteo in meteos[2:])

    def test_get_visit_by_id(self, visits_routes, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        visit = visits_routes[0]

        r = self.client.get(
            url_for(
                "monitorings.api.get_visit_by_id",
                module_code="test",
                id=visit.id_base_visit,
            )
        )

        assert r.status_code == 200
        assert r.json["id_base_visit"] == visit.id_base_visit
        # `module` is explicitly excluded from the schema in get_visit_by_id
        assert "module" not in r.json

    def test_get_visit_by_id_not_found(self, users):
        set_logged_user_cookie(self.client, users["admin_user"])

        r = self.client.get(
            url_for(
                "monitorings.api.get_visit_by_id",
                module_code="test",
                id=999999999,
            )
        )

        assert r.status_code == 404

    def test_get_visits_filters_dataset(self, visits_routes, users, datasets):
        set_logged_user_cookie(self.client, users["admin_user"])
        test_data = (
            ("orphan_dataset", "id_dataset", len(visits_routes)),
            ("orphan_dataset", "dataset_name", len(visits_routes)),
            ("own_dataset", "id_dataset", 0),
            ("own_dataset", "dataset_name", 0),
        )
        for key, value, expected in test_data:
            r = self.client.get(
                url_for(
                    "monitorings.api.get_visits",
                    module_code="test",
                    id_dataset=getattr(datasets[key], value),
                )
            )
            assert len(r.json["items"]) == expected

    def test_post_visit(self, visits_routes, sites, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        site = list(sites.values())[0]

        data = {
            "id_base_site": site.id_base_site,
            "visit_date_min": "2024-01-01",
            "id_dataset": visits_routes[0].id_dataset,
        }

        site.active = False
        db.session.flush()
        r = self.client.post(
            url_for(
                "monitorings.api.post_visit",
                module_code="test",
            ),
            json=data,
        )
        assert r.status_code == 403

        site.active = True
        db.session.flush()
        r = self.client.post(
            url_for(
                "monitorings.api.post_visit",
                module_code="test",
            ),
            json=data,
        )
        assert r.status_code == 200
        assert r.json["id_base_site"] == site.id_base_site
        assert r.json["visit_date_min"] == data["visit_date_min"]

    def test_patch_visit(self, visits_routes, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        visit = visits_routes[0]

        data = {
            "id_base_site": visit.id_base_site,
            "visit_date_min": "2024-02-02",
        }

        site = visit.site
        site.active = False
        db.session.flush()

        r = self.client.patch(
            url_for(
                "monitorings.api.patch_visit",
                module_code="test",
                _id=visit.id_base_visit,
            ),
            json=data,
        )
        assert r.status_code == 403

        site.active = True
        visit.dataset.acquisition_framework.opened = False
        db.session.flush()

        r = self.client.patch(
            url_for(
                "monitorings.api.patch_visit",
                module_code="test",
                _id=visit.id_base_visit,
            ),
            json=data,
        )
        assert r.status_code == 403

        visit.dataset.acquisition_framework.opened = True
        db.session.flush()

        r = self.client.patch(
            url_for(
                "monitorings.api.patch_visit",
                module_code="test",
                _id=visit.id_base_visit,
            ),
            json=data,
        )

        assert r.status_code == 200
        assert r.json["id_base_visit"] == visit.id_base_visit
        assert r.json["visit_date_min"] == data["visit_date_min"]

    def test_patch_visit_not_found(self, visits_routes, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        module_code = "test"

        r = self.client.patch(
            url_for(
                "monitorings.api.patch_visit",
                module_code=module_code,
                _id=999999999,
            ),
            json={},
        )

        assert r.status_code == 404

    def test_delete_visit(self, visits_routes, users):
        set_logged_user_cookie(self.client, users["admin_user"])
        visit = visits_routes[-1]

        site = visit.site
        site.active = False
        db.session.flush()

        r = self.client.delete(
            url_for(
                "monitorings.api.delete_visit",
                _id=visit.id_base_visit,
                module_code="test",
            )
        )

        assert r.status_code == 403

        site.active = True
        db.session.flush()

        r = self.client.delete(
            url_for(
                "monitorings.api.delete_visit",
                _id=visit.id_base_visit,
                module_code="test",
            )
        )

        assert r.status_code == 200
        assert r.json == {"success": "Item is successfully deleted"}

        r = self.client.get(
            url_for(
                "monitorings.api.get_visit_by_id",
                module_code="test",
                id=visit.id_base_visit,
                object_type="visit",
            )
        )
        assert r.status_code == 404

    def test_delete_visit_not_found(self, visits_routes, users):
        set_logged_user_cookie(self.client, users["admin_user"])

        r = self.client.delete(
            url_for("monitorings.api.delete_visit", _id=999999999, module_code="test")
        )

        assert r.status_code == 404
