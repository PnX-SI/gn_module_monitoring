from datetime import date

from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import func, select

from apptax.taxonomie.models import Taxref
from geonature.core.gn_synthese.models import Synthese
from geonature.utils.env import db

from gn_module_monitoring.config.repositories import get_config
from gn_module_monitoring.monitoring.models import (
    TMonitoringModules,
    TMonitoringObservations,
    TMonitoringSites,
    TMonitoringSitesGroups,
    TMonitoringVisits,
)


class TestProcessSyntheseObject:
    """
    Tests de la synchronisation de la synthèse via la fonction
    process_synthese_object de object_utils.
    """

    def test_process_synthese_object(self, install_module_test, datasets, users):
        """
        Test de la fonction `process_synthese_object` de `object_utils` :
        - après la création d'une observation, les données sont insérées dans
          gn_synthese.synthese ;
        - après une mise à jour d'une observation, d'une visite puis d'un site,
          les données sont modifiées dans gn_synthese.synthese ;
        - rien n'est fait pour les groupes de sites.

        NB : l'import de object_utils est fait à l'intérieur du test, comme dans
        test_monitoring_object.py, car ce module initialise le paquet monitoring
        (routes/definitions) et ne doit être importé qu'après la création de
        l'application (fixture `_app`).
        """
        from gn_module_monitoring.monitoring.object_utils import process_synthese_object

        module_code = "test"
        # get_config renvoie un dict immuable : on le copie pour forcer "synthese"
        config = {**get_config(module_code, force=True), "synthese": True}

        module = db.session.scalar(
            select(TMonitoringModules).where(TMonitoringModules.module_code == module_code)
        )
        dataset = datasets["orphan_dataset"]
        admin = users["admin_user"]
        cd_nom_1 = 103536  # Illecebrum verticillatum
        cd_nom_2 = 85740

        # Création d'un site, d'une visite (avec observateur) et d'une observation
        with db.session.begin_nested():
            site = TMonitoringSites(
                id_inventor=admin.id_role,
                id_digitiser=admin.id_role,
                base_site_name="Site synthese",
                geom=from_shape(Point(43, 24), srid=4326),
            )
            db.session.add(site)
            db.session.flush()

            visit = TMonitoringVisits(
                id_base_site=site.id_base_site,
                id_module=module.id_module,
                id_dataset=dataset.id_dataset,
                visit_date_min=date(2025, 1, 1),
                observers=[admin],
                id_digitiser=admin.id_role,
                comments="Commentaire visite",
            )
            db.session.add(visit)
            db.session.flush()

            observation = TMonitoringObservations(
                id_base_visit=visit.id_base_visit,
                cd_nom=cd_nom_1,
                id_digitiser=admin.id_role,
                comments="Commentaire observation",
            )
            db.session.add(observation)
            db.session.flush()

        # 1. Après la création de l'observation : insertion dans gn_synthese.synthese
        result = process_synthese_object(
            module_code, "observation", observation.id_observation, config
        )
        assert result is True

        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert synthese is not None
        assert synthese.entity_source_pk_value == str(observation.id_observation)
        assert synthese.cd_nom == cd_nom_1
        assert synthese.nom_cite == db.session.scalar(
            select(Taxref.nom_complet).where(Taxref.cd_nom == cd_nom_1)
        )
        assert synthese.date_min.date() == date(2025, 1, 1)
        assert synthese.id_module == module.id_module
        assert synthese.id_dataset == dataset.id_dataset
        assert (
            db.session.scalar(
                select(func.ST_X(Synthese.the_geom_4326)).where(
                    Synthese.id_synthese == synthese.id_synthese
                )
            )
            == 43
        )

        # 2. MAJ de l'observation : les données sont modifiées dans gn_synthese.synthese
        with db.session.begin_nested():
            observation.cd_nom = cd_nom_2
            db.session.flush()
        result = process_synthese_object(
            module_code, "observation", observation.id_observation, config
        )
        assert result is True
        db.session.expire_all()
        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert synthese.cd_nom == cd_nom_2
        assert synthese.nom_cite == db.session.scalar(
            select(Taxref.nom_complet).where(Taxref.cd_nom == cd_nom_2)
        )

        # 3. MAJ de la visite : la date est modifiée dans gn_synthese.synthese
        new_visit_date = date(2024, 6, 15)
        with db.session.begin_nested():
            visit.visit_date_min = new_visit_date
            db.session.flush()
        result = process_synthese_object(module_code, "visit", visit.id_base_visit, config)
        assert result is True
        db.session.expire_all()
        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert synthese.date_min.date() == new_visit_date

        # 4. MAJ du site : la géométrie est modifiée dans gn_synthese.synthese
        with db.session.begin_nested():
            site.geom = from_shape(Point(44, 25), srid=4326)
            db.session.flush()
        result = process_synthese_object(module_code, "site", site.id_base_site, config)
        assert result is True
        db.session.expire_all()
        synthese = db.session.scalar(
            select(Synthese).where(Synthese.unique_id_sinp == observation.uuid_observation)
        )
        assert (
            db.session.scalar(
                select(func.ST_X(Synthese.the_geom_4326)).where(
                    Synthese.id_synthese == synthese.id_synthese
                )
            )
            == 44
        )

        # 5. Groupe de sites : aucune donnée insérée dans gn_synthese.synthese
        with db.session.begin_nested():
            sites_group = TMonitoringSitesGroups(sites_group_name="Groupe de sites")
            db.session.add(sites_group)
            db.session.flush()

        nb_synthese_avant = db.session.scalar(select(func.count(Synthese.id_synthese)))
        result = process_synthese_object(
            module_code, "sites_group", sites_group.id_sites_group, config
        )
        assert result is None
        assert nb_synthese_avant == db.session.scalar(select(func.count(Synthese.id_synthese)))
        assert (
            db.session.scalar(
                select(Synthese).where(Synthese.unique_id_sinp == sites_group.uuid_sites_group)
            )
            is None
        )
