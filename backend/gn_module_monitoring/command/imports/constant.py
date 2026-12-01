from sqlalchemy import (
    Integer,
    Float,
    String,
    Boolean,
    Date,
    ARRAY,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from geonature.core.gn_monitoring.models import TBaseSites, TBaseVisits, TObservations
from functools import cache

TYPE_WIDGET = {
    "select": "varchar",
    "checkbox": "varchar",
    "radio": "varchar",
    "html": "text",
    "bool_checkbox": "boolean",
    "number": "integer",
    "multiselect": "varchar",
    "observers": "integer",
    "observers-text": "varchar",
    "media": "varchar",
    "medias": "varchar",
    "date": "date",
    "nomenclature": "integer",
    "datalist": "integer",
    "text": "varchar",
    "textarea": "text",
    "jsonb": "jsonb",
    "time": "varchar",
    "taxonomy": "integer",
    "site": "integer",
    "individuals": "integer",
    "dataset": "integer",
    "municipalities": "integer",
    "areas": "integer",
}

INT_TYPE_UTILS = [
    "user",
    "taxonomy",
    "nomenclature",
    "types_site",
    "module",
    "dataset",
    "site",
    "habitat",
    "sites_group",
    "area",
]

OTHER_TYPE_UTILS = [
    "uuid",
    "date",
]

# Type de widget qui implique que multiple soit à true
MULTI_TYPE_WIDGET = ["multiselect", "checkbox", "municipalities", "areas"]

SQL_DATA_TYPE_MAPPING = {
    "varchar": String,
    "varchar[]": ARRAY(String),
    "text": Text,
    "boolean": Boolean,
    "integer": Integer,
    "integer[]": ARRAY(Integer),
    "number": Float(precision=24),
    "date": Date,
    "jsonb": JSONB,
    "uuid": UUID,
}

FORBIDDEN_SQL_INSTRUCTION = [
    "INSERT ",
    "DELETE ",
    "UPDATE ",
    "EXECUTE ",
    "TRUNCATE ",
    "ALTER ",
    "GRANT ",
    "COPY ",
    "PERFORM ",
    "CASCADE",
]

PERMISSION_LABEL = {
    "MONITORINGS_MODULES": {"label": "modules", "actions": ["R", "U", "E"]},
    "MONITORINGS_GRP_SITES": {"label": "groupes de sites", "actions": ["C", "R", "U", "D"]},
    "MONITORINGS_SITES": {"label": "sites", "actions": ["C", "R", "U", "D"]},
    "MONITORINGS_VISITES": {"label": "visites", "actions": ["C", "R", "U", "D"]},
    "INDIVIDUALS": {"label": "individus", "actions": ["C", "R", "U", "D"]},
    "MONITORINGS_MARKINGS": {"label": "marquages", "actions": ["C", "R", "U", "D"]},
}

ACTION_LABEL = {
    "C": "Créer des",
    "R": "Voir les",
    "U": "Modifier les",
    "D": "Supprimer des",
    "E": "Exporter les",
}

TABLE_NAME_SUBMODULE = {
    "sites_group": "t_sites_groups",
    "site": "t_base_sites",
    "visit": "t_base_visits",
    "observation": "t_observations",
    "observation_detail": "t_observation_details",
}


@cache
def get_core_models() -> dict:
    """
    Get the model of the main table of each entity.

    Returns
    -------
    dict
        Entity code -> model. Entities of ``ENTITIES_NOT_AVAILABLE`` are listed but not imported
        yet.

    Notes
    -----
    Not a module constant: Monitoring models are imported on call since
    ``gn_module_monitoring.monitoring.models`` imports the import actions, which import this
    module (circular import).
    """
    from gn_module_monitoring.monitoring.models import (
        TMonitoringObservationDetails,
        TMonitoringSitesGroups,
    )

    return {
        "sites_group": TMonitoringSitesGroups,
        "site": TBaseSites,
        "visit": TBaseVisits,
        "observation": TObservations,
        "observation_detail": TMonitoringObservationDetails,
    }


ID_FIELD_NAME = {
    "sites_group": "id_sites_group",
    "site": "id_base_site",
    "visit": "id_base_visit",
    "observation": "id_observation",
    "observation_detail": "id_observation_detail",
}

# Columns of the core tables filled by the import itself, not by the user: identifiers of the
# entity and of its parent (see ID_FIELD_NAME), dataset (from `unique_dataset_id`), and columns
# set on insert (see `MonitoringImportActions.import_data_to_destination`)
IMPORT_FILLED_COLUMNS = set(ID_FIELD_NAME.values()) | {
    "id_dataset",
    "id_module",
    "id_digitiser",
    "id_import",
}

UUID_FIELD_NAME = {
    "sites_group": "uuid_sites_group",
    "site": "uuid_base_site",
    "visit": "uuid_base_visit",
    "observation": "uuid_observation",
    "observation_detail": "uuid_observation_detail",
}

TOOLTIPS = {
    "id_base_site_origin": "Identifiant alphanumérique permettant de faire le lien entre les sites et leurs visites si aucun UUID est fourni",
    "id_base_visit_origin": "Identifiant alphanumérique permettant de faire le lien entre les visites et leurs observations si aucun UUID est fourni",
}

ENTITIES_NOT_AVAILABLE = ["sites_group", "observation_detail"]

# Valeur pouvant être retourné suite à l'analyse de la modification du protocole
# cas de la mise à jour d'un module


class ValidationFlag:
    """
    Enumération des flags de validation.
    """

    LABEL = "LABEL"
    FIELDS = "FIELDS"
    NOTHING = "NOTHING"
    INVALID = "INVALID"


# Key added in `bib_fields.type_field_params` for fields required only for some site types
# (fields coming from a type site configuration, see `id_types_site`)
REQUIRED_FOR_TYPES_SITE_KEY = "required_for_types_site"
