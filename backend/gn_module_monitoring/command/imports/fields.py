import click
from sqlalchemy import Integer, delete, exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from pypnnomenclature.models import BibNomenclaturesTypes


from geonature.utils.env import DB
from geonature.core.imports.models import (
    BibFields,
    BibThemes,
)
from geonature.core.imports.utils import get_not_nullable_columns
from utils_flask_sqla.utils import strtobool

from gn_module_monitoring.command.imports.constant import (
    get_core_models,
    ENTITIES_NOT_AVAILABLE,
    IMPORT_FILLED_COLUMNS,
    ID_FIELD_NAME,
    TYPE_WIDGET,
    INT_TYPE_UTILS,
    OTHER_TYPE_UTILS,
    MULTI_TYPE_WIDGET,
    REQUIRED_FOR_TYPES_SITE_KEY,
)


def prepare_fields(
    entity_config: dict,
    entity_code: str,
    id_destination: int,
    parent_data: dict,
):
    """
    Prépare les champs (fields) à insérer dans bib_fields à partir des données spécifiques et génériques.

    Parameters
    ----------
    specific_data : dict
        Données des champs spécifiques du sous-module
    generic_data : dict
        Données des champs génériques du sous-module
    entity_code : str
        Code de l'entité
    id_destination : int
        ID de la destination (table) où insérer les champs
    parent_data : dict
        Données du parent (table) où insérer les champs

    Returns
    -------
    entity_fields : dict
        Contient les champs à insérer dans bib_fields
    """

    entity_fields = {
        "fields": [],
        "label": entity_config.get("label", entity_code),
    }

    ignored_fields = [
        "id_module",  # handled manually
        "id_dataset",  # handled manually
        "id_digitiser",  # handled manually
        "uuid_base_visit",  # handled manually
        "uuid_base_site",  # handled manually
        "uuid_observation",  # handled manually
        "id_base_site",  # generated
        "id_base_visit",  # generated
        "id_observation",  # generated
        "id_nomenclature_type_site",  # handled manually
        "last_visit",  # dynamic
        "nb_visits",  # dynamic
        "nb_observations",  # dynamic
        "nb_individuals",  # dynamic
        "nb_marking_events",  # dynamic
        "medias",  # not importable
        "id_sites_group",  # ignored for now
    ]

    for field_name in entity_config.get("fields", {}):
        if field_name in ignored_fields:
            continue
        field_data = entity_config["fields"][field_name]
        entity_fields["fields"].append(
            monitoring_field_to_bib_field(
                field_data, entity_code, field_name, id_destination, parent_data
            )
        )

    return entity_fields


def determine_field_type(field_data: dict) -> str:
    """
    Détermine le type SQL du champ en fonction du widget et du type utilitaire.

    Parameters
    ----------
    field_data : dict
        Dictionnaire contenant la configuration du champ avec les clés:
        - type_widget: str, optionnel
            Type de widget (défaut: 'text')
        - type_util: str, optionnel
            Type utilitaire pour traitement spécial
        - multiple: bool, optionnel
            Si le champ permet plusieurs valeurs (défaut: False)
        - multi_select: bool, optionnel
            Drapeau alternatif pour valeurs multiples (défaut: False)

        - values: list, optionnel
            Valeurs possibles d'un widget `datalist` (valeurs simples ou objets
            ``{"label": ..., "value": ...}``) : le type est alors déduit de ces valeurs (voir
            ``values_field_type``).

    Returns
    -------
    str
        Type SQL du champ en minuscules ('varchar', 'integer', 'integer[]', etc.)
    """
    type_widget = field_data.get("type_widget", "text")
    type_util = field_data.get("type_util")
    multiple = field_data.get("multiple", field_data.get("multi_select", False))

    # Si le champ est de type checkbox ou multiselect, on considère qu'il permet plusieurs valeurs
    if type_widget in MULTI_TYPE_WIDGET:
        multiple = True

    field_type = "text"
    # Si la propriété `type_utils` existe et correspond à un type de `INT_TYPE_UTILS` (c-a-d relationship)
    if type_util in INT_TYPE_UTILS:
        field_type = "integer"
    elif type_util in OTHER_TYPE_UTILS:
        field_type = type_util
    # Datalist avec une liste de valeurs (sans API) : type déduit des valeurs
    elif type_widget == "datalist" and field_data.get("values"):
        field_type = values_field_type(field_data["values"], multiple)
    # Sinon, on utilise le type définit par le widget
    elif type_widget in TYPE_WIDGET:
        field_type = TYPE_WIDGET[type_widget]

    # Si le champ est multivalue, on ajoute "[]"
    if multiple:
        return field_type + "[]"

    return field_type


def values_field_type(values: list, multiple: bool = False) -> str:
    """
    Déduit le type SQL d'un champ à partir de sa liste de valeurs possibles (propriété `values`
    d'un widget `datalist`), les valeurs étant enregistrées telles quelles par le formulaire.

    Parameters
    ----------
    values : list
        Valeurs possibles : valeurs simples (``["Absence", "Présence"]``) ou objets
        ``{"label": ..., "value": ...}``.
    multiple : bool, optional
        Si le champ permet plusieurs valeurs (seuls les tableaux d'entiers et de textes sont
        gérés par l'import), par défaut False.

    Returns
    -------
    str
        - ``"integer"`` si toutes les valeurs sont des entiers (ex. ``[1, 2]``) ;
        - ``"number"`` si ce sont des nombres dont au moins un décimal (ex. ``[0.25, 4]``),
          ou ``"varchar"`` pour un champ multiple ;
        - ``"varchar"`` sinon (ex. ``["N", "S"]``, ``["1", "2"]``).
    """
    raw_values = [v.get("value") if isinstance(v, dict) else v for v in values]
    raw_values = [v for v in raw_values if v is not None]
    # bool est une sous-classe de int : un booléen n'est pas un entier ici
    if raw_values and all(isinstance(v, int) and not isinstance(v, bool) for v in raw_values):
        return "integer"
    if (
        raw_values
        and not multiple
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_values)
    ):
        return "number"
    return "varchar"


def get_core_column_field_type(entity_code: str, field_name: str, field_type: str) -> str:
    """
    Get the SQL type of a field which is a column of the core table of its entity.

    Parameters
    ----------
    entity_code : str
        Code of the entity (site, visit, observation).
    field_name : str
        Name of the field in the protocol configuration (e.g. ``id_individual``).
    field_type : str
        SQL type determined from the widget (see ``determine_field_type``).

    Returns
    -------
    str
        ``"integer"`` when the field is an integer column of the core table (e.g.
        ``t_observations.id_individual``) but its widget gives a text type, so that the transient
        column matches the destination column. ``field_type`` otherwise.
    """
    model = get_core_models().get(entity_code)
    if (
        model is None
        or entity_code in ENTITIES_NOT_AVAILABLE
        or field_type not in ("text", "varchar")
    ):
        return field_type
    column = model.__table__.columns.get(field_name)
    if column is not None and isinstance(column.type, Integer):
        return "integer"
    return field_type


def is_not_nullable_core_column(entity_code: str, field_name: str) -> bool:
    """
    Tell whether a field is a column of the core table of its entity which can not be NULL.

    Parameters
    ----------
    entity_code : str
        Code of the entity (site, visit, observation).
    field_name : str
        Name of the field in the protocol configuration (e.g. ``cd_nom``).

    Returns
    -------
    bool
        True for a NOT NULL column without default value (see ``get_not_nullable_columns``) which
        is not filled by the import itself (``IMPORT_FILLED_COLUMNS``), e.g.
        ``t_observations.cd_nom``, ``t_base_sites.base_site_name``.
    """
    model = get_core_models().get(entity_code)
    if (
        model is None
        or entity_code in ENTITIES_NOT_AVAILABLE
        or field_name in IMPORT_FILLED_COLUMNS
    ):
        return False
    return field_name in get_not_nullable_columns(model.__table__)


NOMENCLATURE_API_PREFIX = "nomenclatures/nomenclature/"


def get_bool(value, default=False):
    """
    Read a boolean from a configuration property.

    Parameters
    ----------
    value : Any
        The property value: a boolean, or a string (e.g. "true", "no", or a Javascript
        expression).
    default : bool, optional
        Value returned when ``value`` cannot be read as a boolean, by default False.

    Returns
    -------
    bool
        The boolean value.
    """
    if isinstance(value, bool):
        return value
    elif isinstance(value, str):
        try:
            return strtobool(value)
        except ValueError:
            return default
    return default


def is_js_expression(value) -> bool:
    """
    Tell whether a configuration property is a Javascript expression (frontend control).

    Parameters
    ----------
    value : Any
        The property value, e.g. of `hidden` or `required`.

    Returns
    -------
    bool
        True if ``value`` is a string that cannot be read as a boolean, e.g.
        ``"({value}) => value.id_nomenclature_x == 3"``.
    """
    if not isinstance(value, str):
        return False
    try:
        strtobool(value)
        return False
    except ValueError:
        return True


def get_nomenclature_mnemonique(field_data: dict):
    """
    Get the nomenclature type mnemonique of a field.

    Parameters
    ----------
    field_data : dict
        Configuration of the field.

    Returns
    -------
    str or None
        The nomenclature type mnemonique, or None if the field is not a nomenclature field.

    Notes
    -----
    The mnemonique may be given by (in this order):

    - `code_nomenclature_type` (nomenclature widget);
    - `value.code_nomenclature_type` (default value);
    - `type_util` = "types_site" (site types are TYPE_SITE nomenclatures);
    - `api` = "nomenclatures/nomenclature/<MNEMONIQUE>" with `type_util` = "nomenclature"
      (datalist widget, deprecated: will be removed in a future release).
    """
    if "code_nomenclature_type" in field_data:
        return field_data["code_nomenclature_type"]
    value = field_data.get("value")
    if isinstance(value, dict) and "code_nomenclature_type" in value:
        return value["code_nomenclature_type"]
    if field_data.get("type_util") == "types_site":
        return "TYPE_SITE"
    # DEPRECATED: nomenclature datalist widgets (mnemonique read from the `api` URL) are only
    # supported for backward compatibility and will be removed in a future release. Use the
    # `nomenclature` widget with `code_nomenclature_type` instead.
    api = field_data.get("api")
    if (
        field_data.get("type_util") == "nomenclature"
        and isinstance(api, str)
        and api.strip("/").startswith(NOMENCLATURE_API_PREFIX)
    ):
        mnemonique = api.strip("/")[len(NOMENCLATURE_API_PREFIX) :].split("?")[0].split("/")[0]
        return mnemonique or None
    return None


def get_field_name(entity_code, field_name):
    if entity_code == "sites_group":
        return f"g__{field_name}"
    elif entity_code == "observation_detail":
        return f"d__{field_name}"
    return f"{entity_code[0]}__{field_name}"


def monitoring_field_to_bib_field(
    field_data: dict,
    entity_code: str,
    field_name: str,
    id_destination: int,
    parent_data: dict,
):
    """
    Crée un dictionnaire représentant un champ (field) à insérer dans bib_fields.
    """
    mnemonique = get_nomenclature_mnemonique(field_data)
    if mnemonique is not None and not DB.session.scalar(
        exists().where(BibNomenclaturesTypes.mnemonique == mnemonique).select()
    ):
        # bib_fields.mnemonique is a foreign key to bib_nomenclatures_types
        click.secho(
            f"Le champ {entity_code}.{field_name} fait référence à un type de nomenclature "
            f"inexistant ({mnemonique}) : il ne sera pas traité comme une nomenclature lors "
            "de l'import (vérifiez code_nomenclature_type, l'api du champ ou nomenclature.json)",
            fg="yellow",
        )
        mnemonique = None

    # Both hidden and required may be a Javascript expression (frontend control).
    # Such expressions cannot be evaluated server side (future development), hence:
    #  - a field with a JS `hidden` expression is displayed (it may be shown to the user)
    #  - a field with a JS `required` or `hidden` expression is never mandatory, since we
    #    cannot know whether the condition applies to a given row.
    hidden_is_js = is_js_expression(field_data.get("hidden"))
    required_is_js = is_js_expression(field_data.get("required"))

    hidden_value = get_bool(field_data.get("hidden", False), False)
    required_value = get_bool(field_data.get("required", False), False)

    # if a field is (or may be) hidden, it is not required since the user may not fill it
    required_value = (
        required_value and not hidden_value and not hidden_is_js and not required_is_js
    )

    # A column of the core table which can not be NULL (e.g. t_observations.cd_nom) must be
    # filled, unless a default value is given (hidden fields): otherwise the insertion fails.
    if is_not_nullable_core_column(entity_code, field_name) and field_data.get("value") is None:
        required_value = True

    # Fields defined in a type site configuration only apply to sites of these types:
    # they are checked by a dedicated check (see check_types_site_required_fields)
    # instead of being mandatory for every site.
    required_for_types_site = bool(field_data.get("id_types_site")) and required_value
    if required_for_types_site:
        required_value = False

    determined_type_field = get_core_column_field_type(
        entity_code, field_name, determine_field_type(field_data)
    )

    name_field = field_name
    parent_id_field_name = parent_data.get("id_field_name") if parent_data else None

    if name_field not in [ID_FIELD_NAME.get(entity_code), parent_id_field_name]:
        name_field = get_field_name(entity_code, field_name)

    type_field_params = {
        k: v
        for k, v in field_data.items()
        if k not in ["required", "hidden", "type_widget", "attribut_label"]
    }
    if required_for_types_site:
        type_field_params[REQUIRED_FOR_TYPES_SITE_KEY] = True

    return {
        "name_field": name_field,
        "fr_label": field_data.get("attribut_label", ""),
        "eng_label": None,
        "type_field": field_data.get("type_widget", None),
        "type_column": determined_type_field,
        "mandatory": required_value,
        "autogenerated": False,
        "display": not hidden_value,
        "mnemonique": mnemonique,
        "source_field": f"src_{name_field}",
        "dest_field": name_field,
        "multi": False,
        "id_destination": id_destination,
        "mandatory_conditions": None,
        "optional_conditions": None,
        "type_field_params": type_field_params if type_field_params else None,
    }


def insert_bib_field(protocol_data: dict):
    """
    Insère ou met à jour les champs uniques dans `bib_fields`.
    """
    all_fields = []

    for entity_fields in protocol_data.values():
        all_fields.extend(entity_fields["fields"])

    def upsert_field(field):
        values = {**field}
        values.pop("type_column", None)
        if values.get("type_field_params", None) is None:
            values.pop("type_field_params", None)
        set_ = {
            "fr_label": field.get("fr_label"),
            "eng_label": field.get("eng_label"),
            "type_field": field.get("type_field"),
            "type_field_params": field.get("type_field_params", None),
            "mandatory": field.get("mandatory"),
            "autogenerated": field.get("autogenerated"),
            "display": field.get("display"),
            "mnemonique": field.get("mnemonique"),
            "source_field": field.get("source_field"),
            "dest_field": field.get("dest_field"),
            "multi": field.get("multi"),
            "mandatory_conditions": field.get("mandatory_conditions", None),
            "optional_conditions": field.get("optional_conditions", None),
        }
        if set_["type_field_params"] is None:
            del set_["type_field_params"]
        stmt = (
            pg_insert(BibFields)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["name_field", "id_destination"],
                set_=set_,
            )
        )
        DB.session.execute(stmt)

    # Since conditions are based on existing fields sometimes yet not inserted
    # we need to insert them first without conditions
    for field in all_fields:
        without_conditions = field.copy()
        without_conditions.update(
            {
                "mandatory_conditions": None,
                "optional_conditions": None,
            }
        )

        upsert_field(without_conditions)

    field_with_conditions = [
        field
        for field in all_fields
        if field.get("mandatory_conditions", None) or field.get("optional_conditions", None)
    ]
    for field in field_with_conditions:
        upsert_field(field)


def delete_bib_fields(fields: dict):
    """
    Supprime les champs de la table bib_fields.
    """
    field_ids = [f["id_field"] for f in fields]
    DB.session.execute(delete(BibFields).where(BibFields.id_field.in_(field_ids)))
    DB.session.flush()


def has_field_changes(existing: dict, new: dict) -> bool:
    """
    Vérifie si un champ a été modifié en comparant les attributs pertinents.
    """
    relevant_attrs = [
        "fr_label",
        "eng_label",
        "type_field",
        "mandatory",
        "autogenerated",
        "display",
        "mnemonique",
        "source_field",
        "dest_field",
        "multi",
        "mandatory_conditions",
        "optional_conditions",
        "type_field_params",
    ]

    return any(existing.get(attr) != new.get(attr) for attr in relevant_attrs)


def get_themes_dict():
    """Récupère les thèmes depuis bib_themes"""
    themes = DB.session.execute(
        select(BibThemes.id_theme, BibThemes.name_theme).filter(
            BibThemes.name_theme.in_(["general_info", "additional_data"])
        )
    ).all()
    return {theme.name_theme: theme.id_theme for theme in themes}
