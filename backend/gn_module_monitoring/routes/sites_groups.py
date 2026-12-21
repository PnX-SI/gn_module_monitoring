from flask import jsonify, request, g

from gn_module_monitoring.config.utils import get_specific_properties
from marshmallow import EXCLUDE, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import Forbidden

from geonature.utils.env import db
from geonature.core.gn_permissions import decorators as permissions
from geonature.core.gn_permissions.decorators import check_cruved_scope

from gn_module_monitoring import MODULE_CODE
from gn_module_monitoring.constants import ObjectType
from gn_module_monitoring.blueprint import blueprint, blueprint_api
from gn_module_monitoring.config.repositories import get_config
from gn_module_monitoring.monitoring.models import (
    TMonitoringSites,
    TMonitoringSitesGroups,
    TMonitoringModules,
)
from gn_module_monitoring.monitoring.schemas import (
    MonitoringSitesGroupsSchema,
    MonitoringSitesGroupsSchemaCruved,
    add_specific_attributes,
)
from gn_module_monitoring.utils.errors.errorHandler import InvalidUsage
from gn_module_monitoring.utils.routes import (
    filter_params,
    geojson_query,
    get_limit_page,
    get_sort,
    paginate_scope,
    sort,
    process_json_data_for_db_upsert,
)

from gn_module_monitoring.monitoring.utils import MessageServiceMonitoring


@blueprint_api.route("/sites_groups", methods=["GET"])
@blueprint_api.route(
    "/<string:module_code>/sites_groups",
    methods=["GET"],
)
@check_cruved_scope("R", object_code="MONITORINGS_GRP_SITES")
def get_sites_groups(module_code=None):
    object_code = "MONITORINGS_GRP_SITES"
    params = MultiDict(request.args)
    limit, page = get_limit_page(params=params)

    sort_label, sort_dir = get_sort(
        params=params, default_sort="id_sites_group", default_direction="desc"
    )
    query = select(TMonitoringSitesGroups)

    if module_code:
        query = query.where(
            TMonitoringSitesGroups.modules.any(TMonitoringModules.module_code == module_code)
        )

    query = filter_params(TMonitoringSitesGroups, query=query, params=params)

    specific_properties = get_specific_properties(
        TMonitoringSitesGroups, get_config(module_code), ObjectType.SITES_GROUP
    )

    # PATCH order by modules
    if sort_label == "modules":
        query = query.join(TMonitoringSitesGroups.modules)
        module_order = TMonitoringModules.module_label
        if sort_dir == "desc":
            module_order = module_order.desc()
        query = query.order_by(module_order)
    else:
        query = sort(
            TMonitoringSitesGroups,
            query=query,
            sort=sort_label,
            sort_dir=sort_dir,
            specific_properties=specific_properties,
        )

    query_allowed = TMonitoringSitesGroups.filter_by_readable(
        query=query, object_code=object_code, module_code=g.current_module.module_code
    )
    query_allowed = TMonitoringSitesGroups.filter_by_specific(
        query=query_allowed,
        params=params,
        specific_properties=specific_properties,
    )

    if module_code:
        schema = add_specific_attributes(
            MonitoringSitesGroupsSchema, ObjectType.SITES_GROUP, module_code
        )
    else:
        schema = MonitoringSitesGroupsSchema

    return paginate_scope(
        query=query_allowed,
        schema=schema,
        limit=limit,
        page=page,
        object_code=object_code,
        schema_extra_args={"exclude": ("items.medias",)},
    )


@blueprint_api.route(
    "/<string:module_code>/sites_groups/<int:id_sites_group>",
    methods=["GET"],
)
@permissions.check_cruved_scope("R", get_scope=True, object_code="MONITORINGS_GRP_SITES")
def get_sites_group_by_id(scope, module_code, id_sites_group: int):
    sites_group = db.get_or_404(TMonitoringSitesGroups, id_sites_group)
    if not sites_group.has_instance_permission(scope=scope):
        raise Forbidden(
            f"User {g.current_user} cannot read site group {sites_group.id_sites_group}"
        )
    schema = MonitoringSitesGroupsSchemaCruved()

    return schema.dump(sites_group)


@blueprint_api.route("/sites_groups/geometries", methods=["GET"])
@blueprint_api.route("/<string:module_code>/sites_groups/geometries", methods=["GET"])
@check_cruved_scope("R", object_code="MONITORINGS_GRP_SITES")
def get_sites_group_geometries(module_code=None):

    if g.current_module:
        module_code = g.current_module.module_code
    else:
        module_code = MODULE_CODE

    params = request.args.to_dict(flat=True)
    object_code = "MONITORINGS_GRP_SITES"
    query = select(TMonitoringSitesGroups)
    query = TMonitoringSitesGroups.filter_by_readable(
        query=query, module_code=module_code, object_code=object_code
    )
    query = TMonitoringSitesGroups.filter_by_params(query=query, params=params)

    if module_code != MODULE_CODE:
        query = query.where(
            TMonitoringSitesGroups.modules.any(TMonitoringModules.module_code == module_code)
        )

    alias_sites = aliased(TMonitoringSites)
    subquery_not_geom = (
        query.with_only_columns(
            TMonitoringSitesGroups.id_sites_group,
            TMonitoringSitesGroups.sites_group_name,
            func.st_convexHull(func.st_collect(alias_sites.geom)),
        )
        .group_by(TMonitoringSitesGroups.id_sites_group, TMonitoringSitesGroups.sites_group_name)
        .join(
            alias_sites,
            alias_sites.id_sites_group == TMonitoringSitesGroups.id_sites_group,
        )
        .where(TMonitoringSitesGroups.geom == None)
    )
    subquery_with_geom = (
        query.with_only_columns(
            TMonitoringSitesGroups.id_sites_group,
            TMonitoringSitesGroups.sites_group_name,
            TMonitoringSitesGroups.geom,
        ).where(TMonitoringSitesGroups.geom != None)
    ).distinct()

    results = geojson_query(subquery_not_geom.union(subquery_with_geom).alias("grp_site"))

    return jsonify(results)


@blueprint_api.route("/sites_groups/<int:_id>", methods=["PATCH"])
@blueprint_api.route("/<string:module_code>/sites_groups/<int:_id>", methods=["PATCH"])
@permissions.check_cruved_scope("U", get_scope=True, object_code="MONITORINGS_GRP_SITES")
def patch(scope, module_code: str = "generic", _id: int = None):
    sites_group = db.get_or_404(TMonitoringSitesGroups, _id)
    if not sites_group.has_instance_permission(scope=scope):
        raise Forbidden(
            f"User {g.current_user} cannot update site group {sites_group.id_sites_group}"
        )
    post_data = dict(request.get_json())
    sites_group = create_or_update_site_group(post_data, "U", module_code)
    return sites_group


@blueprint_api.route("/sites_groups", methods=["POST"])
@blueprint_api.route("/<string:module_code>/sites_groups", methods=["POST"])
@check_cruved_scope("C", module_code=MODULE_CODE, object_code="MONITORINGS_GRP_SITES")
def post_sites_group(module_code: str = "generic"):
    post_data = dict(request.get_json())
    sites_group = create_or_update_site_group(post_data, "C", module_code)
    return sites_group


@blueprint_api.route("/<string:module_code>/sites_groups/<int:_id>", methods=["DELETE"])
@permissions.check_cruved_scope(
    "D", get_scope=True, module_code=MODULE_CODE, object_code="MONITORINGS_GRP_SITES"
)
def delete(scope, _id: int, module_code: str):
    sites_group = db.get_or_404(TMonitoringSitesGroups, _id)
    if not sites_group.has_instance_permission(scope=scope):
        raise Forbidden(
            f"User {g.current_user} cannot delete site group {sites_group.id_sites_group}"
        )

    canDelete = sites_group.get_entity_cruved().entity.canDo("D")
    if not canDelete.status:
        raise Forbidden(
            MessageServiceMonitoring().getMessage(
                canDelete.reason.value, "Groupe de sites", "Site"
            )
        )

    db.session.delete(sites_group)
    db.session.commit()
    return {"success": "Item is successfully deleted"}, 200


@blueprint.errorhandler(ValidationError)
def handle_validation_error(error):
    return InvalidUsage(
        "Fields cannot be validated, message : {}".format(error.messages),
        status_code=422,
        payload=error.data,
    ).to_dict()


def create_or_update_site_group(post_data: dict, action: str, module_code: str = "generic"):
    """
    Create or update a site group.

    :param post_data: dict containing data to create or update a site group
    :param module_code: str, module code, default is "generic"
    :return: dict, serialized site group
    """
    config = get_config(module_code)
    process_data = process_json_data_for_db_upsert(config, post_data, ObjectType.SITES_GROUP)

    with db.session.begin_nested():
        sites_group = MonitoringSitesGroupsSchema(unknown=EXCLUDE).load(process_data)

        db.session.add(sites_group)
        db.session.flush()
        schema = add_specific_attributes(
            MonitoringSitesGroupsSchema, ObjectType.SITES_GROUP, module_code
        )
        ret = schema(unknown=EXCLUDE).dump(sites_group)
        if ret["entity_cruved"]["object"][action]["status"] == False:
            raise Forbidden(
                MessageServiceMonitoring().getMessage(
                    ret["entity_cruved"]["object"][action]["reason"], "Groupe de sites", "Site"
                )
            )
    db.session.commit()
    return MonitoringSitesGroupsSchema().dump(sites_group)
