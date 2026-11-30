from flask import g, request
from flask.json import jsonify
from flask_login import login_required
from geonature.core.gn_commons.schemas import ModuleSchema
from geonature.core.gn_monitoring.models import BibTypeSite
from geonature.core.gn_permissions import decorators as permissions
from geonature.core.gn_permissions.decorators import check_cruved_scope
from geonature.utils.env import db
from gn_module_monitoring.config.utils import get_specific_properties
from marshmallow import EXCLUDE
from pypnnomenclature.models import TNomenclatures
from sqlalchemy import and_, select
from sqlalchemy.orm import Load
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import Forbidden

from gn_module_monitoring import MODULE_CODE
from gn_module_monitoring.constants import ObjectType
from gn_module_monitoring.blueprint import blueprint, blueprint_api
from gn_module_monitoring.config.repositories import get_config
from gn_module_monitoring.monitoring.models import (
    TMonitoringModules,
    TMonitoringSites,
    cor_module_type,
    cor_site_type,
)
from gn_module_monitoring.monitoring.schemas import (
    BibTypeSiteSchema,
    MonitoringSitesSchema,
    MonitoringSitesSchemaCruved,
    add_specific_attributes,
)
from gn_module_monitoring.routes.modules import get_modules
from gn_module_monitoring.utils.routes import (
    filter_params,
    geojson_query,
    get_limit_page,
    get_objet_with_permission_boolean,
    get_sort,
    paginate,
    paginate_scope,
    process_json_data_for_db_upsert,
    query_all_types_site_from_site_id,
    sort,
    sort_according_to_column_type_for_site,
)

from gn_module_monitoring.monitoring.utils import TranslationServiceMonitoring


@blueprint.route("/sites/types", methods=["GET"])
@login_required
def get_types_site():
    params = MultiDict(request.args)
    limit, page = get_limit_page(params=params)
    sort_label, sort_dir = get_sort(
        params=params, default_sort="id_nomenclature_type_site", default_direction="desc"
    )

    query = filter_params(BibTypeSite, query=select(BibTypeSite), params=params)
    query = sort(query=query, model=BibTypeSite, sort=sort_label, sort_dir=sort_dir)

    return paginate(
        query=query,
        schema=BibTypeSiteSchema,
        limit=limit,
        page=page,
    )


@blueprint.route("/sites/types/label", methods=["GET"])
@login_required
def get_types_site_by_label():
    params = MultiDict(request.args)
    limit, page = get_limit_page(params=params)
    sort_label, sort_dir = get_sort(
        params=params, default_sort="label_fr", default_direction="desc"
    )

    query = (
        select(BibTypeSite)
        .join(BibTypeSite.nomenclature)
        .where(TNomenclatures.label_fr.ilike(f"%{params['label_fr']}%"))
    )
    if sort_dir == "asc":
        query = query.order_by(TNomenclatures.label_fr.asc())

    # See if there are not too much labels since they are used
    # in select in the frontend side. And an infinite select is not
    # implemented
    return paginate(
        query=query,
        schema=BibTypeSiteSchema,
        limit=limit,
        page=page,
    )


@blueprint.route("/sites/types/<int:id_type_site>", methods=["GET"])
@login_required
def get_type_site_by_id(id_type_site):
    res = db.get_or_404(BibTypeSite, id_type_site)

    schema = BibTypeSiteSchema()
    return schema.dump(res)


@blueprint.route("/sites/<int:id_site>/types", methods=["GET"])
@login_required
def get_all_types_site_from_site_id(id_site):
    types_site = query_all_types_site_from_site_id(id_site)
    schema = BibTypeSiteSchema(many=True)
    return schema.dump(types_site)


@blueprint_api.route("/sites", methods=["GET"])
@blueprint_api.route("/<string:module_code>/sites", methods=["GET"])
@check_cruved_scope("R", object_code="MONITORINGS_SITES")
def get_sites(module_code=None):
    OBJECT_CODE = "MONITORINGS_SITES"
    params = MultiDict(request.args)
    limit, page = get_limit_page(params=params)
    sort_label, sort_dir = get_sort(
        params=params, default_sort="id_base_site", default_direction="desc"
    )

    query = select(TMonitoringSites)

    if module_code:
        query = query.where(
            TMonitoringSites.modules.any(TMonitoringModules.module_code == module_code)
        )

    config = get_config(g.current_module.module_code)
    specific_properties = get_specific_properties(TMonitoringSites, config, ObjectType.SITE)

    query = filter_params(TMonitoringSites, query=query, params=params)
    query = sort_according_to_column_type_for_site(
        query, sort_label, sort_dir, specific_properties
    )

    query_allowed = TMonitoringSites.filter_by_readable(
        query=query, object_code=OBJECT_CODE, module_code=g.current_module.module_code
    )

    query_allowed = TMonitoringSites.filter_by_specific(
        query=query_allowed,
        params=params,
        specific_properties=specific_properties,
    )

    schema = add_specific_attributes(MonitoringSitesSchema, ObjectType.SITE, module_code)

    return paginate_scope(
        query=query_allowed,
        schema=schema,
        limit=limit,
        page=page,
        object_code=OBJECT_CODE,
        schema_extra_args={
            "exclude": (
                "items.parents",
                "items.medias",
            )
        },
    )


@blueprint_api.route("/<string:module_code>/sites/<int:id>", methods=["GET"])
@permissions.check_cruved_scope("R", get_scope=True, object_code="MONITORINGS_SITES")
def get_site_by_id(scope, module_code, id):
    site = db.get_or_404(TMonitoringSites, id)
    if not site.has_instance_permission(scope=scope):
        raise Forbidden(f"User {g.current_user} cannot read site {site.id_base_site}")

    schema = add_specific_attributes(MonitoringSitesSchemaCruved, ObjectType.SITE, module_code)

    data = schema().dump(site)
    return data


@blueprint_api.route("/sites/geometries", methods=["GET"])
@check_cruved_scope("R", object_code="MONITORINGS_SITES")
def get_all_site_geometries():
    return _get_site_geometries()


@blueprint_api.route("/<string:module_code>/sites/geometries", methods=["GET"])
@check_cruved_scope("R", object_code="MONITORINGS_SITES")
def get_module_site_geometries(module_code):
    return _get_site_geometries(module_code)


def _get_site_geometries(module_code=None):
    OBJECT_CODE = "MONITORINGS_SITES"
    # params = request.args.to_dict(flat=True)
    params = dict(**request.args)
    types_site = None
    if "types_site" in params:
        types_site = request.args.getlist("types_site")
        if not types_site[0].isdigit():
            # HACK gestionnaire des sites
            # Quand filtre sur type de site envoie une chaine de caractère
            params["types_site_label"] = types_site[0]
            params.pop("types_site")
            types_site = None
        else:
            params["types_site"] = types_site

    if g.current_module:
        module_code = g.current_module.module_code
    else:
        module_code = MODULE_CODE

    query = select(TMonitoringSites)
    query_allowed = TMonitoringSites.filter_by_readable(
        query=query, module_code=module_code, object_code=OBJECT_CODE
    )
    if module_code != MODULE_CODE:
        query_allowed = query_allowed.where(
            TMonitoringSites.modules.any(TMonitoringModules.module_code == module_code)
        )
    query_allowed = query_allowed.with_only_columns(
        TMonitoringSites.id_base_site,
        TMonitoringSites.base_site_name,
        TMonitoringSites.geom,
        TMonitoringSites.id_sites_group,
    ).distinct()
    query_allowed = TMonitoringSites.filter_by_params(query=query_allowed, params=params)

    specific_properties = get_specific_properties(
        TMonitoringSites, get_config(module_code), ObjectType.SITE
    )

    query_allowed = TMonitoringSites.filter_by_specific(
        query=query_allowed,
        params=params,
        specific_properties=specific_properties,
    )
    subquery = query_allowed.subquery()
    result = geojson_query(subquery)

    return jsonify(result)


@blueprint_api.route("/<string:module_code>/sites/<int:id_base_site>/modules", methods=["GET"])
@check_cruved_scope("R", object_code="MONITORINGS_SITES")
def get_module_by_id_base_site(module_code: str, id_base_site: int):
    modules_object = get_modules()
    modules = get_objet_with_permission_boolean(
        modules_object, object_code="MONITORINGS_VISITES", depth=0
    )
    ids_modules_allowed = [module["id_module"] for module in modules if module["cruved"]["R"]]

    query = (
        select(TMonitoringModules)
        .options(Load(TMonitoringModules).raiseload("*"))  # bloque le chargement des relations
        .join(cor_module_type, cor_module_type.c.id_module == TMonitoringModules.id_module)
        .join(
            cor_site_type,
            and_(
                cor_site_type.c.id_type_site == cor_module_type.c.id_type_site,
                cor_site_type.c.id_base_site == id_base_site,
            ),
        )
        .where(TMonitoringModules.id_module.in_(ids_modules_allowed))
        .distinct()
    )
    schema = ModuleSchema()
    result = db.session.scalars(query).all()

    # TODO: Is it usefull to put a limit here? Will there be more than 200 modules?
    # If limit here, implement paginated/infinite scroll on frontend side
    return [schema.dump(res) for res in result]


# TODO: vérfier si c'est utilisé
@blueprint_api.route("/sites/module/<string:module_code>", methods=["GET"])
def get_module_sites(module_code: str):
    # TODO: load with site_categories.json API
    return jsonify({"module_code": module_code})


@blueprint_api.route("/sites", methods=["POST"])
@blueprint_api.route("/<string:module_code>/sites", methods=["POST"])
@check_cruved_scope("C", object_code="MONITORINGS_SITES")
def post_sites(module_code: str = "generic"):
    post_data = dict(request.get_json())
    return create_or_update_site(post_data, 'C', module_code=module_code), 201


@blueprint_api.route("/sites/<int:_id>", methods=["PATCH"])
@blueprint_api.route("/<string:module_code>/sites/<int:_id>", methods=["PATCH"])
@permissions.check_cruved_scope("U", get_scope=True, object_code="MONITORINGS_SITES")
def patch_site(scope, module_code, _id):
    site = db.get_or_404(TMonitoringSites, _id)
    if not site.has_instance_permission(scope=scope):
        raise Forbidden(f"User {g.current_user} cannot update site {site.id_base_site}")
    module_code = "generic"
    post_data = dict(request.get_json())
    if "id_base_site" not in post_data:
        post_data["id_base_site"] = _id
    return create_or_update_site(post_data, 'U', module_code=module_code), 201


@blueprint_api.route("/sites/<int:_id>", methods=["DELETE"])
@blueprint_api.route("/<string:module_code>/sites/<int:_id>", methods=["DELETE"])
@permissions.check_cruved_scope("D", get_scope=True, object_code="MONITORINGS_SITES")
def delete_site(scope, _id, module_code=None):
    site = db.get_or_404(TMonitoringSites, _id)
    if not site.has_instance_permission(scope=scope):
        raise Forbidden(f"User {g.current_user} cannot delete site {site.id_base_site}")

    schema = add_specific_attributes(MonitoringSitesSchemaCruved, ObjectType.SITE, module_code)
    data = schema(exclude=("module",)).dump(site)
    if (data["functional_cruved"]["object"]['D']["status"] == False) :
        raise Forbidden(TranslationServiceMonitoring().translate(data["functional_cruved"]["object"]['D']["reason"]))
    
    db.session.delete(site)
    db.session.commit()
    return {"success": "Item is successfully deleted"}, 200


def create_or_update_site(post_data: dict, action: str, module_code: str = "generic"):
    """
    Create or update a site.

    :param post_data: dict containing data to create or update a site
    :param module_code: str, module code, default is "generic"
    :return: dict, serialized site
    """
    config = get_config(module_code)
    process_data = process_json_data_for_db_upsert(config, post_data, ObjectType.SITE)

    site = MonitoringSitesSchema(unknown=EXCLUDE).load(process_data)

    db.session.add(site)
    db.session.commit()

    ret = MonitoringSitesSchema(unknown=EXCLUDE).dump(site)
    if (ret["functional_cruved"]["object"][action]["status"] == False) :
        db.session.rollback()
        raise Forbidden(TranslationServiceMonitoring().translate(ret["functional_cruved"]["object"][action]["reason"]))

    return ret
