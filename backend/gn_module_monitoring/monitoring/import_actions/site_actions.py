from flask import current_app
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY

from .entity_import_actions_utils import EntityImportActionsUtils

from geonature.core.gn_monitoring.models import cor_module_type
from geonature.core.imports.checks.errors import ImportCodeError
from geonature.core.imports.checks.sql.nomenclature import is_source_empty
from geonature.core.imports.checks.sql.utils import report_erroneous_rows
from gn_module_monitoring.command.imports.constant import REQUIRED_FOR_TYPES_SITE_KEY

from geonature.core.imports.models import TImports

from geonature.core.imports.checks.sql.extra import (
    check_entity_data_consistency,
    disable_duplicated_rows,
    generate_entity_id,
    generate_missing_uuid,
)

from geonature.core.imports.checks.sql import (
    check_altitudes,
    check_duplicate_uuid,
    check_existing_uuid,
    convert_geom_columns,
    do_nomenclatures_mapping,
    generate_missing_uuid_for_id_origin,
)
from geonature.core.imports.utils import (
    get_mapping_data,
    load_transient_data_in_dataframe,
    update_transient_data_from_dataframe,
    compute_bounding_box,
)

from geonature.core.imports.checks.dataframe.geometry import check_geometry

from geonature.core.imports.checks.sql.user import map_observer_matching


class SiteImportActions:
    ENTITY_CODE = "site"
    TABLE_NAME = "t_base_sites"
    ID_FIELD = "id_base_site"
    ID_ORIGIN_FIELD = "id_base_site_origin"
    LINE_NO = "site_line_no"
    UUID_FIELD = "uuid_base_site"
    GEOMETRY_FIELD = "s__geom"
    GEOMETRY_4326_FIELD = "s__geom_4326"
    GEOMETRY_LOCAL_FIELD = "s__geom_local"
    ALTITUDE_MIN_FIELD = "s__altitude_min"
    ALTITUDE_MAX_FIELD = "s__altitude_max"
    LINE_NO = "site_line_no"
    ID_INVENTOR_FIELD = "s__id_inventor"
    TYPES_SITE_FIELD = "s__types_site"

    @staticmethod
    def check_sql(imprt: TImports):
        entity = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        entity_fields, fieldmapped_fields, _ = get_mapping_data(imprt, entity)

        # Check existing uuid
        if SiteImportActions.UUID_FIELD in fieldmapped_fields:
            check_existing_uuid(
                imprt,
                entity,
                fieldmapped_fields.get(SiteImportActions.UUID_FIELD),
                skip=True,  # TODO config
            )

        # Disable duplicated definition row
        if SiteImportActions.UUID_FIELD in fieldmapped_fields:
            disable_duplicated_rows(
                imprt,
                entity,
                fieldmapped_fields,
                fieldmapped_fields.get(SiteImportActions.UUID_FIELD),
            )

        # Check duplicate uuid
        if SiteImportActions.UUID_FIELD in fieldmapped_fields:
            check_duplicate_uuid(
                imprt, entity, fieldmapped_fields.get(SiteImportActions.UUID_FIELD)
            )

        if SiteImportActions.ID_ORIGIN_FIELD in fieldmapped_fields:
            generate_missing_uuid_for_id_origin(
                imprt,
                entity_fields.get(SiteImportActions.UUID_FIELD),
                entity_fields.get(SiteImportActions.ID_ORIGIN_FIELD),
            )
        generate_missing_uuid(
            imprt,
            entity,
            entity_fields.get(SiteImportActions.UUID_FIELD),
            whereclause=None,
        )

        if SiteImportActions.ID_ORIGIN_FIELD in fieldmapped_fields:
            disable_duplicated_rows(
                imprt,
                entity,
                fieldmapped_fields,
                entity_fields.get(SiteImportActions.ID_ORIGIN_FIELD),
            )

        SiteImportActions.check_and_compute_geometries(imprt)

        SiteImportActions.check_altitudes(imprt)

        do_nomenclatures_mapping(imprt, entity, fieldmapped_fields, fill_with_defaults=False)

        SiteImportActions.check_types_site_in_module(imprt)
        SiteImportActions.check_types_site_required_fields(imprt)

        if SiteImportActions.ID_INVENTOR_FIELD in fieldmapped_fields:
            map_observer_matching(imprt, entity, fieldmapped_fields["s__id_inventor"])

        EntityImportActionsUtils.check_cd_nom_on_taxonomy_field(
            imprt, SiteImportActions.ENTITY_CODE
        )

    @staticmethod
    def check_types_site_in_module(imprt: TImports):
        """
        Check that the site types of each site are associated to the module.

        Parameters
        ----------
        imprt : TImports
            The import to check.

        Notes
        -----
        Site types are TYPE_SITE nomenclatures, set through the content mapping. A site with
        at least one type which is not associated to the module (``gn_monitoring.cor_module_type``)
        is reported with a CONDITIONAL_INVALID_DATA error. INVALID_NOMENCLATURE is not used since
        it is already reported on this column for unmapped values (an import can only have one
        error of a given type per column and entity).
        """
        entity = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        transient_table = imprt.destination.get_transient_table()
        types_site_col = transient_table.c[SiteImportActions.TYPES_SITE_FIELD]
        module_types = sa.select(sa.func.array_agg(cor_module_type.c.id_type_site)).where(
            cor_module_type.c.id_module == imprt.destination.id_module
        )
        report_erroneous_rows(
            imprt,
            entity,
            error_type=ImportCodeError.CONDITIONAL_INVALID_DATA,
            error_column=SiteImportActions.TYPES_SITE_FIELD,
            error_comment="Type(s) de site non associé(s) au module",
            whereclause=sa.and_(
                transient_table.c[entity.validity_column].is_(True),
                types_site_col.isnot(None),
                ~types_site_col.contained_by(
                    sa.func.coalesce(module_types.scalar_subquery(), sa.text("'{}'::int[]"))
                ),
            ),
        )

    @staticmethod
    def check_types_site_required_fields(imprt: TImports):
        """
        Check the fields required for some site types only.

        Parameters
        ----------
        imprt : TImports
            The import to check.

        Notes
        -----
        Fields defined in a type site configuration (see ``id_types_site`` in the field
        configuration) are only required for sites of these types: they are not mandatory in
        ``bib_fields`` but flagged with ``REQUIRED_FOR_TYPES_SITE_KEY`` in
        ``type_field_params``. Sites of these types with an empty value are reported with a
        MISSING_VALUE error.
        """
        entity = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        transient_table = imprt.destination.get_transient_table()
        types_site_col = transient_table.c[SiteImportActions.TYPES_SITE_FIELD]
        for entity_field in entity.fields:
            field = entity_field.field
            params = field.type_field_params or {}
            id_types_site = params.get("id_types_site") or []
            if not params.get(REQUIRED_FOR_TYPES_SITE_KEY) or not id_types_site:
                continue
            if field.source_column not in transient_table.c:
                continue
            report_erroneous_rows(
                imprt,
                entity,
                error_type=ImportCodeError.MISSING_VALUE,
                error_column=field.name_field,
                error_comment="Champ obligatoire pour ce type de site",
                whereclause=sa.and_(
                    transient_table.c[entity.validity_column].is_(True),
                    is_source_empty(transient_table.c[field.source_column]),
                    types_site_col.overlap(
                        sa.cast(sa.literal([int(i) for i in id_types_site]), ARRAY(sa.Integer))
                    ),
                ),
            )

    @staticmethod
    def check_dataframe(imprt: TImports, config):
        """
        Check the site data before importing.

        List of checks and data operations (in order of execution):
        - check types
        - check required values
        - convert geom columns
        - check geography
        - check if given geometries are valid (see ST_VALID in PostGIS)

        Parameters
        ----------
        imprt : TImports
            The import to check.

        """

        entity = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)

        entity_fields, _, source_cols = get_mapping_data(imprt, entity)

        # Save column names where the data was changed in the dataframe
        updated_cols = set()

        ### Dataframe checks
        df = load_transient_data_in_dataframe(imprt, entity, source_cols)

        updated_cols |= EntityImportActionsUtils.dataframe_checks(imprt, df, entity, entity_fields)

        geom_field_name = config.get(SiteImportActions.ENTITY_CODE, {}).get("geom_field_name")
        if geom_field_name:
            geom_field_name__local = f"s__{geom_field_name}_local"
            geom_field_name__4326 = f"s__{geom_field_name}_4326"
            geom_field_name__wkt = f"s__{geom_field_name}"
            updated_cols |= check_geometry(
                imprt,
                entity,
                df,
                file_srid=imprt.srid,
                geom_4326_field=entity_fields[geom_field_name__4326],
                geom_local_field=entity_fields[geom_field_name__local],
                wkt_field=entity_fields[geom_field_name__wkt],
                latitude_field=entity_fields["y"],
                longitude_field=entity_fields["x"],
            )

        update_transient_data_from_dataframe(imprt, entity, updated_cols, df)

    @staticmethod
    def generate_id(imprt: TImports):
        entity = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        generate_entity_id(
            imprt,
            entity,
            "gn_monitoring",
            "t_base_sites",
            "uuid_base_site",
            "id_base_site",
        )

    @staticmethod
    def check_entity_data_consistency(imprt: TImports):
        entity = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        _, fieldmapped_fields, _ = get_mapping_data(imprt, entity)

        if SiteImportActions.ID_FIELD in fieldmapped_fields:
            check_entity_data_consistency(
                imprt,
                entity,
                fieldmapped_fields,
                fieldmapped_fields.get(SiteImportActions.ID_FIELD),
            )
        if SiteImportActions.UUID_FIELD in fieldmapped_fields:
            check_entity_data_consistency(
                imprt,
                entity,
                fieldmapped_fields,
                fieldmapped_fields.get(SiteImportActions.UUID_FIELD),
            )

    @staticmethod
    def compute_bounding_box(imprt: TImports):
        from gn_module_monitoring.monitoring.import_actions.observation_actions import (
            ObservationImportActions,
        )
        from gn_module_monitoring.monitoring.import_actions.visit_actions import VisitImportActions

        # Problem with bounding box: the field doesn't have the same name between the transient table and the destination table
        # It  might be the problem

        deepest_child_entity_code = SiteImportActions.ENTITY_CODE

        if EntityImportActionsUtils.is_entity_defined_in_import(
            imprt, ObservationImportActions.ENTITY_CODE
        ):
            deepest_child_entity_code = ObservationImportActions.ENTITY_CODE
        elif EntityImportActionsUtils.is_entity_defined_in_import(
            imprt, VisitImportActions.ENTITY_CODE
        ):
            deepest_child_entity_code = VisitImportActions.ENTITY_CODE

        return compute_bounding_box(
            imprt=imprt,
            geom_entity_code=SiteImportActions.ENTITY_CODE,
            geom_4326_field_name__transient=SiteImportActions.GEOMETRY_FIELD,
            geom_4326_field_name__destination=EntityImportActionsUtils.get_destination_column_name(
                SiteImportActions.GEOMETRY_FIELD
            ),
            child_entity_code=deepest_child_entity_code,
        )

    @staticmethod
    def check_and_compute_geometries(imprt: TImports):
        entity_site = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        fields, _, _ = get_mapping_data(imprt, entity_site)

        convert_geom_columns(
            imprt,
            entity_site,
            geom_4326_field=fields[SiteImportActions.GEOMETRY_4326_FIELD],
            geom_local_field=fields[SiteImportActions.GEOMETRY_LOCAL_FIELD],
        )

    @staticmethod
    def check_altitudes(imprt: TImports):
        entity_site = EntityImportActionsUtils.get_entity(imprt, SiteImportActions.ENTITY_CODE)
        fields, _, _ = get_mapping_data(imprt, entity_site)

        check_altitudes(
            imprt,
            entity_site,
            fields[SiteImportActions.ALTITUDE_MIN_FIELD],
            fields[SiteImportActions.ALTITUDE_MAX_FIELD],
        )
