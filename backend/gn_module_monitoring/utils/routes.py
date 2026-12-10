from flask import Response, g
from flask.json import jsonify

from typing import Tuple, Optional

from marshmallow import Schema
from werkzeug.datastructures import MultiDict

from sqlalchemy import cast, func, text, select, and_, nulls_last, desc
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import RelationshipProperty, load_only, Session
from sqlalchemy.sql.expression import Select

from geonature.utils.env import DB
from geonature.core.gn_permissions.models import PermObject, PermissionAvailable
from geonature.core.gn_monitoring.models import BibTypeSite

from geonature.utils.errors import GeoNatureError

from pypnnomenclature.models import TNomenclatures
from pypnusershub.db.models import User
from gn_module_monitoring.monitoring.models import (
    TBaseSites,
    TModules,
    TMonitoringSites,
    TMonitoringSitesGroups,
    cor_module_type,
    cor_site_type,
)
from gn_module_monitoring.monitoring.schemas import paginate_schema
from gn_module_monitoring.monitoring.queries import _build_join_for_specific_property


def get_limit_page(params: MultiDict) -> Tuple[int]:
    return int(params.pop("limit", 50)), int(params.pop("page", 1))


def get_sort(params: MultiDict, default_sort: str, default_direction) -> Tuple[str]:
    return params.pop("sort", default_sort), params.pop("sort_dir", default_direction)


def paginate(
    query: Select,
    schema: Schema,
    limit: int,
    page: int,
    schema_extra_args: dict = None,
) -> Response:
    result = DB.paginate(query, page=page, per_page=limit, error_out=False)
    pagination_schema = paginate_schema(schema)
    if schema_extra_args is None:
        instance_schema = pagination_schema()
    else:
        instance_schema = pagination_schema(**schema_extra_args)
    data = instance_schema.dump(
        dict(items=result.items, count=result.total, limit=limit, page=page)
    )
    return jsonify(data)


def paginate_scope(
    query: Select,
    schema: Schema,
    limit: int,
    page: int,
    object_code=None,
    schema_extra_args: dict = {},
) -> Response:
    result = DB.paginate(query, page=page, per_page=limit, error_out=False)

    pagination_schema = paginate_schema(schema)

    datas_allowed = pagination_schema(**(schema_extra_args)).dump(
        dict(items=result.items, count=result.total, limit=limit, page=page)
    )

    cruved_item_dict = get_objet_with_permission_boolean(result, object_code=object_code)
    for cruved_item in cruved_item_dict:
        for i, data in enumerate(datas_allowed["items"]):
            if data[data["pk"]] == cruved_item[data["pk"]]:
                datas_allowed["items"][i]["cruved"] = cruved_item["cruved"]
    return jsonify(datas_allowed)


def filter_params(model, query: Select, params: MultiDict) -> Select:
    if len(params) == 0:
        return query

    if getattr(model, "filter_by_params", None):
        return model.filter_by_params(query=query, params=params)
    else:
        raise GeoNatureError("filter_params : La requête n'a pas de méthode filter_by_params")


def sort(
    model, query: Select, sort: str, sort_dir: str, specific_properties: Optional[dict] = None
) -> Select:
    if sort_dir not in ["desc", "asc"]:
        return query

    sort_attr = getattr(model, sort, None)
    if sort_attr is not None and isinstance(
        getattr(sort_attr, "property", None), RelationshipProperty
    ):
        # Le tri porte sur une relation et non sur une colonne : un ORDER BY direct sur
        # une relation génère un produit cartésien (SAWarning "cartesian product") et une
        # requête très lente
        #  le tri est ignoré, on conserve l'ordre par défaut.
        return query
    elif sort_attr is not None:
        order_by = getattr(model, sort)
        if sort_dir == "desc":
            order_by = desc(order_by)
        return query.order_by(nulls_last(order_by))

    if specific_properties and sort in specific_properties:
        field = specific_properties[sort]
        type_util = field.get("type_util")

        if type_util in ("nomenclature", "taxonomy", "user", "area", "habitat", "dataset"):
            query, order_by = _build_join_for_specific_property(
                query, model, sort, specific_properties, type_util, is_outer_join=True
            )
        else:
            # Chaîne vide ou ne contenant que des blancs considérée comme NULL
            # pour qu'elle soit triée en dernier
            order_by = func.nullif(func.btrim(func.jsonb_extract_path_text(model.data, sort)), "")

        if sort_dir == "desc":
            order_by = desc(order_by)
        return query.order_by(nulls_last(order_by))

    return query


def geojson_query(subquery) -> bytes:
    subquery_name = "q"
    subquery = subquery.alias(subquery_name)
    query = select(
        func.json_build_object(
            text("'type'"),
            text("'FeatureCollection'"),
            text("'features'"),
            func.json_agg(cast(func.st_asgeojson(subquery), JSON)),
        )
    )
    result = DB.session.execute(query.limit(1)).first()
    if len(result) > 0:
        return result[0]
    return b""


def get_sites_groups_from_module_id(module_id: int):
    query = (
        select(TMonitoringSitesGroups)
        .options(
            # Load(TMonitoringSitesGroups).raiseload("*"),
            load_only(TMonitoringSitesGroups.id_sites_group)
        )
        .join(
            TMonitoringSites,
            TMonitoringSites.id_sites_group == TMonitoringSitesGroups.id_sites_group,
        )
        .join(cor_site_type, cor_site_type.c.id_base_site == TBaseSites.id_base_site)
        .join(
            BibTypeSite,
            BibTypeSite.id_nomenclature_type_site == cor_site_type.c.id_type_site,
        )
        .join(
            cor_module_type,
            cor_module_type.c.id_type_site == BibTypeSite.id_nomenclature_type_site,
        )
        .join(TModules, TModules.id_module == cor_module_type.c.id_module)
        .where(TModules.id_module == module_id)
    )
    return DB.session.scalars(query).all()


def query_all_types_site_from_site_id(id_site: int):
    query = (
        select(BibTypeSite)
        .join(
            cor_site_type,
            BibTypeSite.id_nomenclature_type_site == cor_site_type.c.id_type_site,
        )
        .join(TBaseSites, cor_site_type.c.id_base_site == TBaseSites.id_base_site)
        .where(cor_site_type.c.id_base_site == id_site)
    )

    return DB.session.scalars(query).unique().all()


def query_all_types_site_from_module_id(id_module: int = None, *, session: Session = DB.session):
    query = select(BibTypeSite)
    if id_module:
        query = query.join(
            cor_module_type,
            BibTypeSite.id_nomenclature_type_site == cor_module_type.c.id_type_site,
        )
        query = query.where(cor_module_type.c.id_module == id_module)
    return session.scalars(query).unique().all()


def sort_according_to_column_type_for_site(query, sort_label, sort_dir, specific_properties):
    if sort_label == "types_site":
        query = query.outerjoin(TMonitoringSites.types_site).join(BibTypeSite.nomenclature)
        if sort_dir == "asc":
            query = query.order_by(TNomenclatures.label_fr.asc())
        else:
            query = query.order_by(TNomenclatures.label_fr.desc())
    elif sort_label == "id_inventor":
        query = query.outerjoin(TMonitoringSites.inventor)
        if sort_dir == "asc":
            query = query.order_by(nulls_last(User.nom_complet.asc()))
        else:
            query = query.order_by(nulls_last(User.nom_complet.desc()))
    else:
        query = sort(
            TMonitoringSites,
            query=query,
            sort=sort_label,
            sort_dir=sort_dir,
            specific_properties=specific_properties,
        )
    return query


def get_object_list_monitorings():
    """
    récupère objets permissions liés au module MONITORINGS

    :return:
    """
    try:
        object_list_monitorings = DB.session.execute(
            select(
                PermObject.code_object,
            )
            .join(PermissionAvailable, PermissionAvailable.id_object == PermObject.id_object)
            .join(
                TModules,
                and_(
                    TModules.id_module == PermissionAvailable.id_module,
                    TModules.module_code == "MONITORINGS",
                ),
            )
            .group_by(PermObject.code_object)
        ).all()
        return object_list_monitorings
    except Exception as e:
        raise GeoNatureError("MONITORINGS - get_object_list_monitorings : {}".format(str(e)))


def get_objet_with_permission_boolean(
    objects, depth: int = 0, module_code=None, object_code=None, id_role=None
):
    if id_role is None:
        id_role = g.current_user.id_role
    objects_out = []
    for object in objects:
        if module_code:
            cruved_object = object._get_cruved_scope(
                module_code=module_code, object_code=object_code
            )
        elif hasattr(object, "module"):
            cruved_object = object._get_cruved_scope(
                module_code=object.module.module_code, object_code=object_code
            )
        elif hasattr(object, "module_code"):
            cruved_object = object._get_cruved_scope(
                module_code=object.module_code, object_code=object_code
            )
        else:
            cruved_object = object._get_cruved_scope(object_code=object_code)
        object_out = object.as_dict(depth=depth)

        if hasattr(object, "module_code"):
            object_out["cruved"] = object.get_permission_by_action(
                module_code=object.module_code, object_code=object_code
            )
        else:
            object_out["cruved"] = object.has_permission(cruved_object=cruved_object)
        objects_out.append(object_out)
    return objects_out


def process_json_data_for_db_upsert(config, properties, object_type):
    """
    Process json data for db upsert.

    This function takes a configuration for a object and a dictionary of properties.
    It checks which properties are specific to the object type and adds them to the "data" key in the properties dictionary.
    It also checks which properties are not in the object type schema, the generic schema or the module schema and adds them to the "data" key in the properties dictionary.
    Finally, it returns the processed properties dictionary.

    :param config: dict, configuration for a object
    :param properties: dict, dictionary of properties
    :return: dict, processed properties dictionary
    """
    from gn_module_monitoring.monitoring.definitions import MonitoringModels_dict
    from gn_module_monitoring.config.utils import get_specific_properties

    data = {}
    class_object_type = MonitoringModels_dict[object_type]
    specific_properties = get_specific_properties(class_object_type, config, object_type)
    for attribut_name, attribut_value in specific_properties.items():
        if "type_widget" in attribut_value and attribut_value["type_widget"] != "html":
            if attribut_name in properties:
                val = properties.pop(attribut_name)
                data[attribut_name] = val

    if data:
        properties["data"] = data
    else:
        properties["data"] = {}

    # On ajoute les propriétés associées aux types de l'objet qui ne sont ni dans le schema specific
    # ni dans generic ou appartenant au modèle
    prop_remaining_to_check = list(properties.keys())
    for prop in prop_remaining_to_check:
        is_in_model = hasattr(class_object_type, prop)
        if (
            not is_in_model
            and prop not in config[object_type]["fields"].keys()
            and prop != "id_module"
            and prop != "data"
        ):
            properties["data"][prop] = properties.pop(prop)

    # Traitement des champs de type nomenclature
    # doublement du stockage : id et label
    properties = process_json_data_nomenclature(specific_properties, properties)

    return properties


def process_json_data_nomenclature(specific_properties, properties):
    # Cas particulier des champs de type nomenclature
    #  On ajoute la propriété _label_mon_champ avec le label_defaut de la nomenclature

    for attribut_name, attribut_value in specific_properties.items():

        if attribut_value.get("type_util", None) == "nomenclature":
            if not attribut_name in properties["data"]:
                continue
            value = properties["data"][attribut_name]
            if isinstance(value, (list, tuple)):
                value = list(value)
            else:
                value = [value]

            labels = DB.session.scalars(
                select(TNomenclatures.label_default).where(
                    TNomenclatures.id_nomenclature.in_(value)
                )
            ).all()
            properties["data"][f"_label_{attribut_name}"] = "|".join(labels)

    return properties
