"""
Modèles SQLAlchemy pour les modules de suivi
"""

from typing import Any, Optional

import geoalchemy2

from flask import g

from uuid import uuid4

from sqlalchemy import join, select, func, and_
from sqlalchemy.orm import Mapped, column_property, aliased, mapped_column, synonym

from sqlalchemy.dialects.postgresql import JSONB, UUID

from utils_flask_sqla.serializers import serializable
from utils_flask_sqla_geo.serializers import geoserializable

from sqlalchemy.ext.hybrid import hybrid_property

from geonature.utils.env import DB
from geonature.core.gn_commons.models import TMedias
from geonature.core.gn_monitoring.models import (
    TBaseSites,
    TBaseVisits,
    cor_module_type,
    cor_site_type,
    BibTypeSite,
    cor_visit_observer,
    TObservations,
    TIndividuals,
    TMarkingEvent,
    corIndividualModule,
)
from geonature.core.gn_meta.models import TDatasets
from geonature.core.gn_commons.models import TModules
from geonature.core.gn_permissions.tools import has_any_permissions_by_action

from pypnusershub.db.models import User

from gn_module_monitoring.monitoring.queries import (
    GnMonitoringGenericFilter as MonitoringQuery,
    ObservationDetailsQuery,
    SitesQuery,
    SitesGroupsQuery,
    VisitQuery,
    ObservationsQuery,
    IndividualsQuery,
    MarkingsQuery,
)

from gn_module_monitoring.monitoring.base import (
    EntityCruvedRoot,
    EntityCruvedReason
)


class PermissionModel:
    def has_permission(
        self,
        cruved_object={"C": False, "R": False, "U": False, "D": False, "E": False, "V": False},
    ):
        cruved_object_out = {}
        for action_key, action_value in cruved_object.items():
            cruved_object_out[action_key] = self.has_instance_permission(scope=action_value)
        return cruved_object_out

    def get_permission_by_action(self, module_code=None, object_code=None):
        return has_any_permissions_by_action(module_code=module_code, object_code=object_code)


cor_sites_group_module = DB.Table(
    "cor_sites_group_module",
    DB.Column(
        "id_sites_group",
        DB.Integer,
        DB.ForeignKey("gn_monitoring.t_sites_groups.id_sites_group"),
        primary_key=True,
    ),
    DB.Column(
        "id_module",
        DB.Integer,
        DB.ForeignKey(TModules.id_module),
        primary_key=True,
    ),
    schema="gn_monitoring",
)


@serializable
class TMonitoringObservationDetails(DB.Model, PermissionModel, ObservationDetailsQuery):
    __tablename__ = "t_observation_details"
    __table_args__ = {"schema": "gn_monitoring"}

    id_observation_detail: Mapped[int] = mapped_column(DB.Integer, primary_key=True, unique=True)

    id_observation: Mapped[Optional[int]] = mapped_column(
        DB.ForeignKey("gn_monitoring.t_observations.id_observation")
    )
    data: Mapped[Optional[Any]] = mapped_column(JSONB)
    uuid_observation_detail: Mapped[Optional[Any]] = mapped_column(
        UUID(as_uuid=True), default=uuid4
    )

    medias = DB.relationship(
        TMedias,
        primaryjoin=(TMedias.uuid_attached_row == uuid_observation_detail),
        foreign_keys=[TMedias.uuid_attached_row],
        overlaps="medias,medias",
    )

    def has_instance_permission(self, scope):
        # Récupération de la permission des observations
        if self.id_observation:
            return DB.session.get(
                TMonitoringObservations, self.id_observation
            ).has_instance_permission(scope)
        else:
            return True

    def is_acquisition_framework_open(self) :
        return self.observation.is_acquisition_framework_open()

    def is_site_active(self) :
        return self.observation.is_site_active()

    def get_entity_cruved(self) :
        entityCruved = EntityCruvedRoot()
        isAfOpen = self.is_acquisition_framework_open()
        isSiteActive = self.is_site_active()
        entityCruved.checkAcquisitionFrameOpenAndSiteActive(isAfOpen, isSiteActive)
        return entityCruved


@serializable
class TMonitoringObservations(TObservations, PermissionModel, ObservationsQuery):
    __tablename__ = "t_observation_complements"
    __table_args__ = {"schema": "gn_monitoring"}
    __mapper_args__ = {
        "polymorphic_identity": "monitoring_observation",
    }

    data: Mapped[Optional[Any]] = mapped_column(JSONB)

    id_observation: Mapped[int] = mapped_column(
        DB.ForeignKey("gn_monitoring.t_observations.id_observation"),
        primary_key=True,
    )

    medias = DB.relationship(
        TMedias,
        primaryjoin=(TMedias.uuid_attached_row == TObservations.uuid_observation),
        foreign_keys=[TMedias.uuid_attached_row],
        overlaps="medias",
    )

    observation_details = DB.relation(
        TMonitoringObservationDetails,
        primaryjoin=(id_observation == TMonitoringObservationDetails.id_observation),
        foreign_keys=[TMonitoringObservationDetails.id_observation],
        cascade="all,delete",
    )

    @hybrid_property
    def organism_actors(self):
        # return self.digitiser.id_organisme
        actors_organism_list = []
        if isinstance(self.digitiser, list):
            for actor in self.digitiser:
                if actor.id_organisme is not None:
                    actors_organism_list.append(actor.id_organisme)
        elif isinstance(self.digitiser, User):
            actors_organism_list.append(self.digitiser.id_organisme)
        return actors_organism_list

    def has_instance_permission(self, scope):
        if scope == 0:
            return False
        elif scope in (1, 2):
            if (
                g.current_user.id_role == self.id_digitiser
            ):  # or g.current_user in self.user_actors:
                return True
            if scope == 2 and g.current_user.id_organisme in self.organism_actors:
                return True
            # Récupération de la permission des visites
            if self.id_base_visit:
                return DB.session.get(
                    TMonitoringVisits, self.id_base_visit
                ).has_instance_permission(scope)
        elif scope == 3:
            return True

    def is_acquisition_framework_open(self) :
        return self.visit.is_acquisition_framework_open()

    def is_site_active(self) :
        return self.visit.is_site_active()

    def get_entity_cruved(self) :
        entityCruved = EntityCruvedRoot()
        isAfOpen = self.is_acquisition_framework_open()
        isSiteActive = self.is_site_active()
        if (entityCruved.checkAcquisitionFrameOpenAndSiteActive(isAfOpen, isSiteActive) == True) :
            hasChildren = len(self.observation_details)
            entityCruved.checkHasChildren(hasChildren)
        return entityCruved


TMonitoringObservationDetails.observation = DB.relationship(
    TMonitoringObservations,
    primaryjoin=(
        TMonitoringObservations.id_observation == TMonitoringObservationDetails.id_observation
    ),
    foreign_keys=[TMonitoringObservationDetails.id_observation],
    overlaps="observation_details",
)


@serializable
class TMonitoringVisits(TBaseVisits, PermissionModel, VisitQuery):
    __tablename__ = "t_visit_complements"
    __table_args__ = {"schema": "gn_monitoring"}
    __mapper_args__ = {
        "polymorphic_identity": "monitoring_visit",
    }

    id_base_visit: Mapped[int] = mapped_column(
        DB.ForeignKey("gn_monitoring.t_base_visits.id_base_visit"),
        primary_key=True,
    )

    data: Mapped[Optional[Any]] = mapped_column(JSONB)

    medias = DB.relationship(
        TMedias,
        primaryjoin=(TMedias.uuid_attached_row == TBaseVisits.uuid_base_visit),
        foreign_keys=[TMedias.uuid_attached_row],
        overlaps="medias,medias",
    )

    observers = DB.relationship(User, lazy="joined", secondary=cor_visit_observer)

    observations = DB.relation(
        "TMonitoringObservations",
        lazy="select",
        primaryjoin=(TObservations.id_base_visit == TBaseVisits.id_base_visit),
        foreign_keys=[TObservations.id_base_visit],
        cascade="all,delete",
        overlaps="visit",
    )

    nb_observations = column_property(
        select(func.count(TObservations.id_base_visit))
        .where(TObservations.id_base_visit == id_base_visit)
        .scalar_subquery()
    )

    module = DB.relationship(
        TModules,
        lazy="select",
        primaryjoin=(TModules.id_module == TBaseVisits.id_module),
        foreign_keys=[TBaseVisits.id_module],
        uselist=False,
    )

    @hybrid_property
    def organism_actors(self):
        # return self.digitiser.id_organisme
        actors_organism_list = []
        if isinstance(self.digitiser, list):
            for actor in self.digitiser:
                if actor.id_organisme is not None:
                    actors_organism_list.append(actor.id_organisme)
        elif isinstance(self.observers, list):
            for actor in self.observers:
                if actor.id_organisme is not None:
                    actors_organism_list.append(actor.id_organisme)
        elif isinstance(self.digitiser, User):
            actors_organism_list.append(self.digitiser.id_organisme)
        return actors_organism_list

    def has_instance_permission(self, scope):
        # Filtre sur le contexte du module
        # Si dans un sous module, on ne peut voir que les
        #  visites de ce module

        if getattr(g, "current_module", None):
            if (
                not g.current_module.module_code == "MONITORINGS"
                and not self.id_module == g.current_module.id_module
            ):
                return False

        # Filtre sur les permissions
        if scope == 0:
            return False
        elif scope in (1, 2):
            if g.current_user.id_role == self.id_digitiser or any(
                observer.id_role == g.current_user.id_role for observer in self.observers
            ):  # or g.current_user in self.user_actors:
                return True
            if scope == 2 and g.current_user.id_organisme in self.organism_actors:
                return True
        elif scope == 3:
            return True

    def is_acquisition_framework_open(self) :
        return self.dataset.acquisition_framework.opened

    def is_site_active(self) :
        return self.site.active

    def get_entity_cruved(self) :
        entityCruved = EntityCruvedRoot()
        isAfOpen = self.is_acquisition_framework_open()
        isSiteActive = self.is_site_active()
        if (entityCruved.checkAcquisitionFrameOpenAndSiteActive(isAfOpen, isSiteActive) == True) :
            hasChildren = self.nb_observations > 0
            entityCruved.checkHasChildren(hasChildren)
        return entityCruved
        


TObservations.visit = DB.relationship(
    TMonitoringVisits,
    lazy="select",
    primaryjoin=(TMonitoringVisits.id_base_visit == TObservations.id_base_visit),
    foreign_keys=[TObservations.id_base_visit],
    uselist=False,
)


@geoserializable(geoCol="geom", idCol="id_base_site")
class TMonitoringSites(TBaseSites, PermissionModel, SitesQuery):
    __tablename__ = "t_site_complements"
    __table_args__ = {"schema": "gn_monitoring"}
    __mapper_args__ = {
        "polymorphic_identity": "monitoring_site",
    }

    id_base_site: Mapped[int] = mapped_column(
        DB.ForeignKey("gn_monitoring.t_base_sites.id_base_site"), primary_key=True
    )

    id_sites_group: Mapped[Optional[int]] = mapped_column(
        DB.ForeignKey(
            "gn_monitoring.t_sites_groups.id_sites_group",
        ),
    )
    sites_group = DB.relationship(
        "TMonitoringSitesGroups",
        back_populates="sites",
        uselist=False,
    )

    data: Mapped[Optional[Any]] = mapped_column(JSONB)

    modules = DB.relationship(
        "TMonitoringModules",
        uselist=True,  # pourquoi pas par defaut ?
        secondaryjoin=lambda: TMonitoringModules.id_module == cor_module_type.c.id_module,
        primaryjoin=(id_base_site == cor_site_type.c.id_base_site),
        secondary=join(
            cor_site_type,
            cor_module_type,
            cor_site_type.c.id_type_site == cor_module_type.c.id_type_site,
        ),
        foreign_keys=[cor_site_type.c.id_base_site, cor_module_type.c.id_module],
        lazy="select",
        viewonly=True,
    )

    visits = DB.relationship(
        TMonitoringVisits,
        lazy="select",
        primaryjoin=(TBaseSites.id_base_site == TBaseVisits.id_base_site),
        foreign_keys=[TBaseVisits.id_base_site],
        cascade="all,delete",
        overlaps="t_base_visits",
    )

    medias = DB.relationship(
        TMedias,
        lazy="select",
        primaryjoin=(TMedias.uuid_attached_row == TBaseSites.uuid_base_site),
        foreign_keys=[TMedias.uuid_attached_row],
        cascade="all",
        overlaps="medias",
    )

    last_visit = column_property(
        select(func.max(TBaseVisits.visit_date_min))
        .where(TBaseVisits.id_base_site == id_base_site)
        .scalar_subquery()
    )

    geom_geojson = column_property(func.ST_AsGeoJSON(TBaseSites.geom), deferred=True)

    types_site = DB.relationship("BibTypeSite", secondary=cor_site_type, overlaps="sites")

    nb_individuals = column_property(
        select(func.count(func.distinct(TIndividuals.id_individual)))
        .join_from(
            TBaseVisits, TObservations, TBaseVisits.id_base_visit == TObservations.id_base_visit
        )
        .join_from(
            TObservations, TIndividuals, TObservations.id_individual == TIndividuals.id_individual
        )
        .where(TBaseVisits.id_base_site == id_base_site)
        .correlate_except(
            TBaseVisits
        )  # Correlate permet d'éviter une répétition de la condition WHERE  dans la sous requête
        .scalar_subquery()
    )

    @hybrid_property
    def last_visit(self):
        query = select(func.max(TBaseVisits.visit_date_min)).where(
            TBaseVisits.id_base_site == self.id_base_site
        )
        # Filtre sur le contexte du module
        # Si dans un sous module, on ne dénombre les visites de ce module
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS":
                query = query.where(TMonitoringVisits.id_module == g.current_module.id_module)
        return DB.session.scalar(query)

    @last_visit.expression
    def last_visit(cls):
        query = select(func.max(TBaseVisits.visit_date_min)).where(
            TBaseVisits.id_base_site == cls.id_base_site
        )
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS":
                query = query.where(TMonitoringVisits.id_module == g.current_module.id_module)
        return query.scalar_subquery()

    @hybrid_property
    def nb_visits(self):
        query = select(func.count(TBaseVisits.id_base_site)).where(
            TBaseVisits.id_base_site == self.id_base_site
        )
        # Filtre sur le contexte du module
        # Si dans un sous module, on ne dénombre les visites de ce module
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS":
                query = query.where(TMonitoringVisits.id_module == g.current_module.id_module)
        return DB.session.scalar(query)

    @nb_visits.expression
    def nb_visits(cls):
        query = select(func.count(TBaseVisits.id_base_site)).where(
            TBaseVisits.id_base_site == cls.id_base_site
        )
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS":
                query = query.where(TMonitoringVisits.id_module == g.current_module.id_module)
        return query.scalar_subquery()

    @hybrid_property
    def organism_actors(self):
        actors_organism_list = []
        if isinstance(self.inventor, list):
            for actor in self.inventor:
                if actor.id_organisme is not None:
                    actors_organism_list.append(actor.id_organisme)
        else:
            if hasattr(self.inventor, "id_organisme"):
                actors_organism_list.append(self.inventor.id_organisme)
        return actors_organism_list

    def has_instance_permission(self, scope):
        # Filtre sur le contexte du module
        # Si dans un sous module, on ne peut voir que les
        #  site du type de ce module
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS" and (
                not (set(g.current_module.types_site) & set(self.types_site))
            ):
                return False

        if scope == 0:
            return False
        elif scope in (1, 2):
            if (
                g.current_user.id_role == self.id_digitiser
                or g.current_user.id_role == self.id_inventor
            ):  # or g.current_user in self.user_actors:
                return True
            if scope == 2 and g.current_user.id_organisme in self.organism_actors:
                return True
        elif scope == 3:
            return True
        return False

    @hybrid_property
    def nb_marking_events(self):
        query = (
            select(func.count(func.distinct(TMarkingEvent.id_marking)))
            .where(TMarkingEvent.id_base_marking_site == self.id_base_site)
            .correlate_except(TMarkingEvent)
        )
        return DB.session.scalar(query)

    @nb_marking_events.expression
    def nb_marking_events(cls):
        query = (
            select(func.count(func.distinct(TMarkingEvent.id_marking)))
            .where(TMarkingEvent.id_base_marking_site == cls.id_base_site)
            .correlate_except(TMarkingEvent)
        )

        return query.scalar_subquery()


    def get_entity_cruved(self) :
        entityCruved = EntityCruvedRoot()
        isSiteActive = self.active
        ### quand un site est inactif, il doit quand même rester éditable 
        ### car sinon on ne pourra jamais le rendre à nouveau actif
        ### cela n'influe donc pas sur ses permissions lui-même. 
        ### Par contre, on peut considérer que les enfants sont affectés
        if (isSiteActive == False) :  
            for action in ['C', 'U', 'V', 'D'] :
                entityCruved.setChildrenCanDo(action, False, EntityCruvedReason.InactiveSite)

        else :
            hasChildren = self.nb_visits > 0
            entityCruved.checkHasChildren(hasChildren)
        return entityCruved


# TMonitoringVisits.site = DB.relationship(
#     TMonitoringSites,
#     lazy="select",
#     primaryjoin=(TMonitoringSites.id_base_site == TMonitoringVisits.id_base_site),
#     foreign_keys=[TMonitoringVisits.id_base_site],
#     uselist=False,
# )


@geoserializable(geoCol="geom", idCol="id_sites_group")
class TMonitoringSitesGroups(DB.Model, PermissionModel, SitesGroupsQuery):
    __tablename__ = "t_sites_groups"
    __table_args__ = {"schema": "gn_monitoring"}

    id_sites_group: Mapped[int] = mapped_column(DB.Integer, primary_key=True, unique=True)
    id_digitiser: Mapped[Optional[int]] = mapped_column(
        DB.Integer, DB.ForeignKey("utilisateurs.t_roles.id_role")
    )

    digitiser = DB.relationship(
        User, primaryjoin=(User.id_role == id_digitiser), foreign_keys=[id_digitiser]
    )
    uuid_sites_group: Mapped[Any] = mapped_column(UUID(as_uuid=True), default=uuid4)

    sites_group_name: Mapped[Optional[str]] = mapped_column(DB.Unicode)
    sites_group_code: Mapped[Optional[str]] = mapped_column(DB.Unicode)
    sites_group_description: Mapped[Optional[str]] = mapped_column(DB.Unicode)

    comments: Mapped[Optional[str]] = mapped_column(DB.Unicode)
    geom: Mapped[Optional[Any]] = mapped_column(
        geoalchemy2.types.Geometry("GEOMETRY", 4326, nullable=True)
    )
    data: Mapped[Optional[Any]] = mapped_column(JSONB)

    medias = DB.relationship(
        TMedias,
        primaryjoin=(TMedias.uuid_attached_row == uuid_sites_group),
        foreign_keys=[TMedias.uuid_attached_row],
        overlaps="medias",
    )

    sites = DB.relationship(
        TMonitoringSites,
        uselist=True,  # pourquoi pas par defaut ?
        primaryjoin=(TMonitoringSites.id_sites_group == id_sites_group),
        foreign_keys=[TMonitoringSites.id_sites_group],
        lazy="select",
        back_populates="sites_group",
    )

    modules = DB.relationship(
        "TMonitoringModules",
        secondary=cor_sites_group_module,
        uselist=True,
        back_populates="sites_groups",
    )

    nb_sites = column_property(
        select(func.count(TMonitoringSites.id_sites_group))
        .where(TMonitoringSites.id_sites_group == id_sites_group)
        .scalar_subquery()
    )

    altitude_min: Mapped[Optional[int]] = mapped_column(DB.Integer)
    altitude_max: Mapped[Optional[int]] = mapped_column(DB.Integer)

    geom_geojson = column_property(
        select(func.st_asgeojson(func.st_convexHull(func.st_collect(TMonitoringSites.geom))))
        .where(
            TMonitoringSites.id_sites_group == id_sites_group,
        )
        .scalar_subquery()
    )

    @hybrid_property
    def nb_visits(self):
        query = select(func.count(TMonitoringVisits.id_base_site)).where(
            TMonitoringVisits.id_base_site == TMonitoringSites.id_base_site,
            TMonitoringSites.id_sites_group == self.id_sites_group,
        )
        # Filtre sur le contexte du module
        # Si dans un sous module, on ne dénombre que les visites de ce module
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS":
                query = query.where(TMonitoringVisits.id_module == g.current_module.id_module)
        return DB.session.scalar(query)

    @nb_visits.expression
    def nb_visits(cls):
        query = select(func.count(TMonitoringVisits.id_base_site)).where(
            TMonitoringVisits.id_base_site == TMonitoringSites.id_base_site,
            TMonitoringSites.id_sites_group == cls.id_sites_group,
        )
        if getattr(g, "current_module", None):
            if not g.current_module.module_code == "MONITORINGS":
                query = query.where(TMonitoringVisits.id_module == g.current_module.id_module)
        return query.as_scalar()

    @hybrid_property
    def organism_actors(self):
        # return self.digitiser.id_organisme
        actors_organism_list = []
        if isinstance(self.digitiser, list):
            for actor in self.digitiser:
                if actor.id_organisme is not None:
                    actors_organism_list.append(actor.id_organisme)
        elif isinstance(self.digitiser, User):
            actors_organism_list.append(self.digitiser.id_organisme)
        return actors_organism_list

    def has_instance_permission(self, scope):
        if scope == 0:
            return False
        elif scope in (1, 2):
            if (
                g.current_user.id_role == self.id_digitiser
            ):  # or g.current_user in self.user_actors:
                return True
            if scope == 2 and g.current_user.id_organisme in self.organism_actors:
                return True
        elif scope == 3:
            return True

    def get_entity_cruved(self) :
        entityCruved = EntityCruvedRoot()
        hasChildren = self.nb_sites > 0
        entityCruved.checkHasChildren(hasChildren)
        return entityCruved


@serializable
class TMonitoringModules(TModules, PermissionModel, MonitoringQuery):
    __tablename__ = "t_module_complements"
    __table_args__ = {"schema": "gn_monitoring"}
    __mapper_args__ = {
        "polymorphic_identity": "monitoring_module",
    }
    # Hack to avoid circular import
    from gn_module_monitoring.monitoring.import_actions.actions import MonitoringImportActions

    __import_actions__ = MonitoringImportActions

    id_module: Mapped[int] = mapped_column(
        DB.ForeignKey("gn_commons.t_modules.id_module"),
        primary_key=True,
        unique=True,
    )

    uuid_module_complement: Mapped[Any] = mapped_column(UUID(as_uuid=True), default=uuid4)

    id_list_observer: Mapped[Optional[int]] = mapped_column(DB.Integer)
    id_list_taxonomy: Mapped[Optional[int]] = mapped_column(DB.Integer)
    cd_nom: Mapped[Optional[int]] = mapped_column(DB.Integer)

    taxonomy_display_field_name: Mapped[Optional[str]] = mapped_column(DB.Unicode)
    b_synthese: Mapped[Optional[bool]] = mapped_column(DB.Boolean)
    b_draw_sites_group: Mapped[Optional[bool]] = mapped_column(DB.Boolean)

    medias = DB.relationship(
        TMedias,
        primaryjoin=(TMedias.uuid_attached_row == uuid_module_complement),
        foreign_keys=[TMedias.uuid_attached_row],
        lazy="select",
        overlaps="medias,medias",
    )

    # TODO: restore it with CorCategorySite
    sites = DB.relationship(
        "TMonitoringSites",
        uselist=True,  # pourquoi pas par defaut ?
        primaryjoin=(id_module == cor_module_type.c.id_module),
        secondaryjoin=(TMonitoringSites.id_base_site == cor_site_type.c.id_base_site),
        secondary=join(
            cor_site_type,
            cor_module_type,
            cor_site_type.c.id_type_site == cor_module_type.c.id_type_site,
        ),
        foreign_keys=[cor_site_type.c.id_base_site, cor_module_type.c.id_module],
        lazy="select",
        viewonly=True,
    )

    sites_groups = DB.relationship(TMonitoringSitesGroups, secondary=cor_sites_group_module)

    individuals = DB.relationship(
        "TMonitoringIndividuals",
        lazy="select",
        enable_typechecks=False,
        secondary=corIndividualModule,
        primaryjoin=(corIndividualModule.c.id_module == id_module),
        secondaryjoin=(corIndividualModule.c.id_individual == TIndividuals.id_individual),
        foreign_keys=[corIndividualModule.c.id_individual, corIndividualModule.c.id_module],
        overlaps="modules",
        # viewonly=True,
    )

    types_site = DB.relationship(
        "BibTypeSite",
        secondary=cor_module_type,
    )
    data: Mapped[Optional[Any]] = mapped_column(JSONB)

    visits = DB.relationship(
        TMonitoringVisits,
        lazy="select",
        primaryjoin=(id_module == TMonitoringVisits.id_module),
        foreign_keys=[TMonitoringVisits.id_module],
        cascade="all",
        overlaps="sites,sites_group,module",
    )

    def get_entity_cruved(self) :
        entityCruved = EntityCruvedRoot()
        entityCruved.setAllCanDo(False, EntityCruvedReason.CannotBeModified)
        entityCruved.setCanDo('U', True)
        return entityCruved


@serializable
class TMonitoringMarkingEvent(TMarkingEvent, PermissionModel, MarkingsQuery):
    pass


@serializable
class TMonitoringIndividuals(TIndividuals, PermissionModel, IndividualsQuery):
    data = synonym("additional_data")
    nb_sites = column_property(
        select(func.count(func.distinct(TMonitoringSites.id_base_site)))
        .join_from(
            TObservations, TBaseVisits, TBaseVisits.id_base_visit == TObservations.id_base_visit
        )
        .join_from(
            TBaseVisits,
            TMonitoringSites,
            TMonitoringSites.id_base_site == TBaseVisits.id_base_site,
        )
        .where(TObservations.id_individual == TIndividuals.id_individual)
        .correlate_except(
            TBaseVisits
        )  # Correlate permet d'éviter une répétition de la condition WHERE  dans la sous requête
        .scalar_subquery()
    )

    # Redéfinition de la relation marking pour utiliser la classe TMonitoringMarkingEvent
    #   qui hérite de PermissionModel pour le CRUVED
    markings = DB.relationship(
        TMonitoringMarkingEvent,
        primaryjoin=(TIndividuals.id_individual == TMonitoringMarkingEvent.id_individual),
    )


TMonitoringMarkingEvent.individual = DB.relationship(
    TMonitoringIndividuals,
    lazy="select",
    primaryjoin=(TMonitoringIndividuals.id_individual == TMonitoringMarkingEvent.id_individual),
    foreign_keys=[TMonitoringMarkingEvent.id_individual],
    uselist=False,
    viewonly=True,
)

TMonitoringVisits.site = DB.relationship(
    TMonitoringSites,
    lazy="select",
    primaryjoin=(TMonitoringSites.id_base_site == TMonitoringVisits.id_base_site),
    foreign_keys=[TMonitoringVisits.id_base_site],
    uselist=False,
    viewonly=True,
)
