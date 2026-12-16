import json
from math import ceil

from geonature.core.imports.models import BibFields
from geonature.core.gn_monitoring.models import cor_site_type

from gn_module_monitoring.monitoring.models import (
    TMonitoringObservations,
    TMonitoringSites,
    TMonitoringVisits,
)
import sqlalchemy as sa
from sqlalchemy.inspection import inspect
from sqlalchemy.orm import aliased, joinedload
from geonature.core.imports.actions import ImportActions, ImportStatisticsLabels
from geonature.core.imports.checks.sql.core import check_orphan_rows, init_rows_validity
from geonature.core.imports.models import Entity, TImports
from geonature.core.imports.utils import get_line_no_batches
from geonature.core.gn_monitoring.models import CorVisitObserver


from geonature.utils.env import db

from flask import current_app
from werkzeug.exceptions import Conflict

import typing


from .entity_import_actions_utils import EntityImportActionsUtils
from gn_module_monitoring.command.imports.constant import (
    get_core_models,
    ENTITIES_NOT_AVAILABLE,
)
from gn_module_monitoring.monitoring.import_actions.site_actions import SiteImportActions
from gn_module_monitoring.monitoring.import_actions.visit_actions import VisitImportActions
from gn_module_monitoring.monitoring.import_actions.observation_actions import (
    ObservationImportActions,
)
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert

# PostgreSQL functions accept at most 100 arguments (50 key / value pairs)
JSON_BUILD_OBJECT_MAX_PAIRS = 50


def build_jsonb_object(json_args: list):
    """
    Build a JSONB object from a flat list of keys and values.

    Parameters
    ----------
    json_args : list
        Keys and values, alternately (as given to ``json_build_object``).

    Returns
    -------
    sqlalchemy.sql.elements.ColumnElement
        The JSONB object. Since PostgreSQL functions accept at most 100 arguments, protocols with
        more than 50 additional fields are built with several ``jsonb_build_object`` merged with
        ``||``.
    """
    chunk_size = 2 * JSON_BUILD_OBJECT_MAX_PAIRS
    chunks = [
        sa.func.jsonb_build_object(*json_args[start : start + chunk_size])
        for start in range(0, len(json_args), chunk_size)
    ]
    result = chunks[0]
    for chunk in chunks[1:]:
        result = result.op("||")(chunk)
    return sa.type_coerce(result, JSONB)


def get_entity_model(entity: Entity):
    if entity.code in ENTITIES_NOT_AVAILABLE:
        return None
    return get_core_models().get(entity.code)


def get_entity_model_complements(entity: Entity):
    if entity.code == "site":
        return TMonitoringSites
    elif entity.code == "visit":
        return TMonitoringVisits
    elif entity.code == "observation":
        return TMonitoringObservations

    return None


class MonitoringImportActions(ImportActions):

    @staticmethod
    def statistics_labels() -> typing.List[ImportStatisticsLabels]:
        return [
            {"key": "site_count", "value": "Nombre de sites importés"},
            {"key": "visit_count", "value": "Nombre de visites importées"},
            {"key": "observation_count", "value": "Nombre d'observations importées"},
            {"key": "taxa_count", "value": "Nombre de taxons importés"},
        ]

    # Some field params appears to be dynamic
    # They must be handled on the fly
    # Ex. process
    # {
    #   "api": "users/menu/__MODULE.ID_LIST_OBSERVER",
    #   ...
    # }
    # TO
    # "api": "users/menu/2",
    @staticmethod
    def process_fields(destination, entities):
        from gn_module_monitoring.config.repositories import get_config

        config = get_config(destination.code)
        customs = config["custom"]
        for entity in entities:
            for theme in entity["themes"]:
                for field in theme["fields"]:
                    type_field_params = field["type_field_params"]
                    if isinstance(type_field_params, dict):
                        for k, v in type_field_params.items():
                            if isinstance(v, str):
                                for c_k, c_v in customs.items():
                                    if isinstance(c_v, (str, int, float)) and c_k in v:
                                        v = v.replace(c_k, str(c_v))
                                field["type_field_params"][k] = v

        return entities

    # The output of this method is NEVER used
    @staticmethod
    def preprocess_transient_data(imprt: TImports, df) -> None:
        pass

    @staticmethod
    def check_transient_data(task, logger, imprt: TImports) -> None:
        from gn_module_monitoring.config.repositories import get_config

        config = get_config(imprt.destination.code)

        isVisit = EntityImportActionsUtils.is_entity_defined_in_import(
            imprt, VisitImportActions.ENTITY_CODE
        )
        isObservation = EntityImportActionsUtils.is_entity_defined_in_import(
            imprt, ObservationImportActions.ENTITY_CODE
        )

        task.update_state(state="PROGRESS", meta={"progress": 0})
        init_rows_validity(imprt)
        task.update_state(state="PROGRESS", meta={"progress": 0.05})
        check_orphan_rows(imprt)
        task.update_state(state="PROGRESS", meta={"progress": 0.1})

        # We first check site and visit consistency in order to avoid checking
        # incoherent data
        SiteImportActions.check_entity_data_consistency(imprt)
        if isVisit:
            VisitImportActions.check_entity_data_consistency(imprt)

        # Rows referencing existing sites / visits / observations are skipped before any
        # other check, so that children can be imported into existing parents.
        EntityImportActionsUtils.skip_existing_entities(
            imprt, SiteImportActions.ENTITY_CODE, SiteImportActions.UUID_FIELD
        )
        if isVisit:
            EntityImportActionsUtils.skip_existing_entities(
                imprt, VisitImportActions.ENTITY_CODE, VisitImportActions.UUID_FIELD
            )
        if isObservation:
            EntityImportActionsUtils.skip_existing_entities(
                imprt, ObservationImportActions.ENTITY_CODE, ObservationImportActions.UUID_FIELD
            )

        # We run dataframes checks before SQL checks in order to avoid
        # check_types overriding generated values during SQL checks.
        SiteImportActions.check_dataframe(imprt, config)
        if isVisit:
            VisitImportActions.check_dataframe(imprt)
        if isObservation:
            ObservationImportActions.check_dataframe(imprt)

        SiteImportActions.check_sql(imprt)
        if isVisit:
            VisitImportActions.check_sql(imprt)
        if isObservation:
            ObservationImportActions.check_sql(imprt)

    @staticmethod
    def import_data_to_destination(imprt: TImports) -> None:
        isVisit = EntityImportActionsUtils.is_entity_defined_in_import(
            imprt, VisitImportActions.ENTITY_CODE
        )
        isObservation = EntityImportActionsUtils.is_entity_defined_in_import(
            imprt, ObservationImportActions.ENTITY_CODE
        )

        transient_table = imprt.destination.get_transient_table()
        entities = {
            entity.code: entity
            for entity in (
                db.session.scalars(
                    sa.select(Entity)
                    .where(Entity.destination == imprt.destination)
                    .options(joinedload(Entity.fields))
                    .order_by(Entity.order)
                )
                .unique()
                .all()
            )
        }
        SiteImportActions.generate_id(imprt)
        if isVisit:
            VisitImportActions.generate_id(imprt)
        if isObservation:
            ObservationImportActions.generate_id(imprt)

        if isVisit:
            VisitImportActions.set_parent_id_from_line_no(imprt)
        if isObservation:
            ObservationImportActions.set_parent_id_from_line_no(imprt)

        for entity in entities.values():
            print(f"--------- {entity.code}")

            entity_fields = EntityImportActionsUtils.get_destination_fields(imprt, entity)

            core_dest_col_names = ["id_import", "id_digitiser"]
            core_select_cols = [
                sa.literal(imprt.id_import).label("id_import"),
                sa.literal(imprt.authors[0].id_role).label("id_digitiser"),
            ]
            complement_fields = []
            destination_model = get_entity_model(entity)
            destination_table = destination_model.__table__
            destination_col_names = list(destination_table.columns.keys())

            # Add default values for hidden fields (lockstep with core_dest_col_names). Hidden
            # specific fields (not a column of the destination table) go to the complements.
            default_values = EntityImportActionsUtils.get_default_values_for_hidden_fields(
                imprt, entity.code
            )
            complement_default_values = {}
            for field, default_value in default_values.items():
                dest_col_name = EntityImportActionsUtils.get_destination_column_name(
                    field.dest_field
                )
                if dest_col_name not in destination_col_names:
                    complement_default_values[dest_col_name] = default_value
                elif dest_col_name not in core_dest_col_names:
                    core_dest_col_names.append(dest_col_name)
                    core_select_cols.append(sa.literal(default_value).label(dest_col_name))

            # Add core fields (lockstep with core_dest_col_names)
            for field in entity_fields:
                dest_col_name = EntityImportActionsUtils.get_destination_column_name(
                    field.dest_field
                )
                if (
                    dest_col_name in destination_col_names
                    and dest_col_name not in core_dest_col_names
                ):
                    core_dest_col_names.append(dest_col_name)
                    core_select_cols.append(
                        transient_table.c[field.dest_field].label(dest_col_name)
                    )
                else:
                    complement_fields.append(field)

            if entity.code == "visit":
                core_dest_col_names.append("id_module")
                core_select_cols.append(sa.literal(imprt.destination.id_module).label("id_module"))

            core_select_stmt = (
                sa.select(*core_select_cols)
                .where(transient_table.c.id_import == imprt.id_import)
                .where(transient_table.c[entity.validity_column] == True)
                .order_by(transient_table.c.line_no)
            )

            # IF NO ENTITY to INSERT continue
            count_entity_to_import = db.session.scalar(
                sa.select(sa.func.count("*")).select_from(core_select_stmt.subquery())
            )
            if count_entity_to_import < 1:
                continue

            id_col_name = f"id_base_{entity.code}"
            json_args = []
            for field in complement_fields:
                complement_name = EntityImportActionsUtils.get_destination_column_name(
                    field.dest_field
                )
                if complement_name in complement_default_values:
                    continue  # default value of a hidden field, see below
                json_args.extend([complement_name, transient_table.c[field.dest_field]])
            for complement_name, default_value in complement_default_values.items():
                json_args.extend(
                    [
                        complement_name,
                        sa.cast(sa.literal(json.dumps(default_value)), JSONB),
                    ]
                )

            complement_select_stmt = None
            model_complements = get_entity_model_complements(entity)
            if model_complements is not None:
                cols = [sa.text("'{}'::JSONB as data")]
                if len(json_args):
                    cols = [build_jsonb_object(json_args).label("data")]
                if entity.code != "observation":
                    cols.insert(0, transient_table.c[id_col_name])
                complement_select_stmt = (
                    sa.select(*cols)
                    .where(transient_table.c.id_import == imprt.id_import)
                    .where(transient_table.c[entity.validity_column] == True)
                    .order_by(
                        transient_table.c.line_no
                    )  # Required for the process of inserting observation complements
                )

            types_site_select_stmt = None
            if entity.code == "site":
                types_site_select_stmt = (
                    sa.select(
                        transient_table.c["id_base_site"],
                        sa.func.unnest(transient_table.c["s__types_site"]).label("id_type_site"),
                    )
                    .where(transient_table.c.id_import == imprt.id_import)
                    .where(transient_table.c[entity.validity_column] == True)
                )

            batch_size = current_app.config["IMPORT"]["INSERT_BATCH_SIZE"]
            batches = get_line_no_batches(imprt, batch_size)
            batch_count = len(batches)
            row_count = 0
            for batch, (min_line_no, max_line_no) in enumerate(batches):
                core_select = core_select_stmt.filter(
                    transient_table.c["line_no"] >= min_line_no,
                    transient_table.c["line_no"] < max_line_no,
                )

                if entity.code == "observation":
                    sql_query_obs = (
                        pg_insert(destination_table)
                        .from_select(names=core_dest_col_names, select=core_select)
                        .returning(destination_table.c.id_observation)
                    )
                    result = db.session.execute(sql_query_obs)
                    created_ids = result.scalars().all()
                    row_count += result.rowcount

                    if complement_select_stmt is not None:
                        obs_ordered_cte = (
                            sa.select(
                                destination_table.c.id_observation,
                                sa.func.row_number()
                                .over(order_by=destination_table.c.id_observation)
                                .label("row_num"),
                            )
                            .where(destination_table.c.id_observation.in_(created_ids))
                            .cte("obs_ordered")
                        )

                        comp_cte = (
                            complement_select_stmt.add_columns(
                                sa.func.row_number()
                                .over(order_by=transient_table.c.line_no)
                                .label("row_num")
                            )
                            .filter(
                                transient_table.c["line_no"] >= min_line_no,
                                transient_table.c["line_no"] < max_line_no,
                            )
                            .cte("comp_cte")
                        )

                        final_select = sa.select(
                            obs_ordered_cte.c.id_observation, comp_cte.c.data
                        ).select_from(
                            obs_ordered_cte.join(
                                comp_cte, obs_ordered_cte.c.row_num == comp_cte.c.row_num
                            )
                        )

                        final_insert = sa.insert(model_complements).from_select(
                            ["id_observation", "data"], final_select
                        )
                        db.session.execute(final_insert)
                else:
                    core_insert_stmt = sa.insert(destination_model).from_select(
                        names=core_dest_col_names, select=core_select
                    )
                    row_count += db.session.execute(core_insert_stmt).rowcount

                    if complement_select_stmt is not None:
                        db.session.execute(
                            sa.insert(model_complements).from_select(
                                names=[id_col_name, "data"],
                                select=complement_select_stmt.filter(
                                    transient_table.c["line_no"] >= min_line_no,
                                    transient_table.c["line_no"] < max_line_no,
                                ),
                            )
                        )

                    if types_site_select_stmt is not None:
                        db.session.execute(
                            sa.insert(cor_site_type).from_select(
                                ["id_base_site", "id_type_site"],
                                types_site_select_stmt.filter(
                                    transient_table.c["line_no"] >= min_line_no,
                                    transient_table.c["line_no"] < max_line_no,
                                ),
                            )
                        )

                yield (batch + 1) / batch_count
            imprt.statistics.update({f"{entity.code}_count": row_count})

            if entity.code == "visit" and MonitoringImportActions.is_observer_mapping_enabled():
                # If the visit observers were mapped
                if "v__observers" in imprt.fieldmapping:
                    observers_field = next(
                        (
                            ef.field
                            for ef in entity.fields
                            if ef.field.name_field == "v__observers"
                        ),
                        None,
                    )
                    # If visit was mapped with an observers set as a constant, or with user
                    # identifiers (e.g. datalist of users, not an "observers" widget whose
                    # values are observer names matched during the observer mapping step)
                    if imprt.fieldmapping["v__observers"].get(
                        "constant_value", None
                    ) is not None or (
                        observers_field is not None and observers_field.type_field != "observers"
                    ):
                        db.session.execute(
                            sa.insert(CorVisitObserver).from_select(
                                ["id_base_visit", "id_role"],
                                sa.select(
                                    transient_table.c.id_base_visit,
                                    sa.func.unnest(transient_table.c["v__observers"]).label(
                                        "id_role"
                                    ),
                                )
                                .where(transient_table.c["v__observers"] != None)
                                .where(transient_table.c.id_import == imprt.id_import)
                                .where(transient_table.c[entity.validity_column] == True),
                            )
                        )
                    else:
                        # If visit observers are originate from the source file and were mapped during the import process
                        ImportActions.bind_matched_observers(
                            imprt,
                            transient_table,
                            "src_v__observers",
                            "id_base_visit",
                            CorVisitObserver,
                            ["id_base_visit", "id_role"],
                        )

        imprt.statistics.update(ObservationImportActions.compute_taxa_statistics(imprt))

        # filter empty statistics
        statistics_0_keys = []
        for key, value in imprt.statistics.items():
            if value == 0:
                statistics_0_keys.append(key)
        for key in statistics_0_keys:
            imprt.statistics.pop(key)

    @staticmethod
    def remove_data_from_destination(imprt: TImports) -> None:
        """
        Same as ImportActions.remove_data_from_destination, except for the
        sites_group -> site relationship: t_base_sites has no foreign key to
        t_sites_groups (the real link is on gn_monitoring.t_site_complements,
        TMonitoringSites), so the generic FK-based join from core raises
        NoForeignKeysError for this one entity pair.
        """
        entities = db.session.scalars(
            sa.select(Entity)
            .where(Entity.destination == imprt.destination)
            .order_by(sa.desc(Entity.order))
        ).all()
        for entity in entities:
            parent_table = entity.get_destination_table()
            if entity.childs:
                for child in entity.childs:
                    child_table = child.get_destination_table()
                    (parent_pk,) = inspect(parent_table).primary_key.columns
                    (child_pk,) = inspect(child_table).primary_key.columns
                    if entity.code == "sites_group" and child.code == "site":
                        complements_table = TMonitoringSites.__table__
                        join_clause = parent_table.join(
                            complements_table,
                            parent_table.c.id_sites_group
                            == complements_table.c.id_sites_group,
                        ).join(
                            child_table,
                            complements_table.c.id_base_site == child_table.c.id_base_site,
                        )
                    else:
                        join_clause = parent_table.join(child_table)
                    # Looking for parent rows belonging to this import with child rows
                    # not belonging to this import.
                    # We use is_distinct_from to match rows with NULL id_import.
                    query = (
                        sa.select(parent_pk, sa.func.array_agg(child_pk))
                        .select_from(join_clause)
                        .where(
                            parent_table.c.id_import == imprt.id_import,
                            child_table.c.id_import.is_distinct_from(imprt.id_import),
                        )
                        .group_by(parent_pk)
                    )
                    orphans = db.session.execute(query).fetchall()
                    if orphans:
                        description = "L’import ne peut pas être supprimé car cela provoquerai la suppression de données ne provenant pas de cet import :"
                        description += "<ul>"
                        for id_parent, ids_child in orphans:
                            description += (
                                f"<li>{entity.label} {id_parent} : "
                                f"{child.label}s {*ids_child, }</li>"
                            )
                        description += "</ul>"
                        raise Conflict(description)
            db.session.execute(
                sa.delete(parent_table).where(parent_table.c.id_import == imprt.id_import)
            )

    @staticmethod
    def report_plot(imprt: TImports):
        return None

    @staticmethod
    def compute_bounding_box(imprt: TImports):
        # Problem with bounding box: the field doesn't have the same name between the transient table and the destination table
        # It  might be the problem
        return SiteImportActions.compute_bounding_box(imprt)
