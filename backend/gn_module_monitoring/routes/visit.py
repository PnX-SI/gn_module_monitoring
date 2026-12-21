from flask import request, g
from marshmallow import EXCLUDE
from werkzeug.exceptions import Forbidden
from werkzeug.datastructures import MultiDict

from sqlalchemy import select, func, nulls_last, desc
from sqlalchemy.orm import joinedload

from geonature.utils.env import db
from geonature.core.gn_permissions import decorators as permissions
from geonature.core.gn_permissions.tools import get_scope

from pypnusershub.db.models import User

from gn_module_monitoring.config.repositories import get_config
from gn_module_monitoring.config.utils import get_specific_properties
from gn_module_monitoring.constants import ObjectType
from gn_module_monitoring.blueprint import blueprint_api
from gn_module_monitoring.monitoring.models import (
    TMonitoringVisits,
    TMonitoringModules,
    cor_visit_observer,
)
from gn_module_monitoring.monitoring.schemas import (
    MonitoringVisitsSchemaCruved,
    MonitoringVisitsSchema,
    add_specific_attributes,
)

from geonature.core.gn_meta.models import TDatasets

from gn_module_monitoring.monitoring.utils import MessageServiceMonitoring


from gn_module_monitoring.utils.routes import (
    filter_params,
    get_limit_page,
    get_sort,
    paginate_scope,
    process_json_data_for_db_upsert,
    sort,
    get_objet_with_permission_boolean,
)
from gn_module_monitoring.routes.modules import get_modules


@blueprint_api.route("/<string:module_code>/visits/<int:_id>", methods=["DELETE"])
@permissions.check_cruved_scope("D", get_scope=True, object_code="MONITORINGS_VISITES")
def delete_visit(scope, _id, module_code):
    visit = db.get_or_404(TMonitoringVisits, _id)
    if not visit.has_instance_permission(scope=scope):
        raise Forbidden(f"User {g.current_user} cannot delete visit {visit.id_base_visit}")

    canDelete = visit.get_entity_cruved().canDo("D")
    if not canDelete.status:
        raise Forbidden(
            MessageServiceMonitoring().getMessage(canDelete.reason.value, "Visite", "Observation")
        )

    db.session.delete(visit)
    db.session.commit()
    return {"success": "Item is successfully deleted"}, 200


@blueprint_api.route("/<string:module_code>/visits", methods=["POST"])
@permissions.check_cruved_scope("C", object_code="MONITORINGS_VISITES")
def post_visit(module_code):
    post_data = dict(request.get_json())
    return create_or_update_visit(post_data, action="C", module_code=module_code)


@blueprint_api.route("/<string:module_code>/visits/<int:_id>", methods=["PATCH"])
@permissions.check_cruved_scope("U", get_scope=True, object_code="MONITORINGS_VISITES")
def patch_visit(scope, module_code: str, _id: int):
    visit = db.get_or_404(TMonitoringVisits, _id)
    if not visit.has_instance_permission(scope=scope):
        raise Forbidden(f"User {g.current_user} cannot update visit {visit.id_base_visit}")
    post_data = dict(request.get_json())
    if not "id_base_visit" in post_data:
        post_data["id_base_visit"] = _id
    return create_or_update_visit(post_data, action="U", module_code=module_code)


@blueprint_api.route("/visits", methods=["GET"])
@blueprint_api.route("/<string:module_code>/visits", methods=["GET"])
def get_visits(module_code=None):
    params = MultiDict(request.args)
    limit, page = get_limit_page(params=params)
    sort_label, sort_dir = get_sort(
        params=params, default_sort="id_base_visit", default_direction="desc"
    )
    modules_object = get_modules()

    # FIXME: check permission according to module in param if any
    # Retrieves visits that do not depend on modules
    OBJECT_CODE = "MONITORINGS_VISITES"

    modules = get_objet_with_permission_boolean(modules_object, object_code=OBJECT_CODE)
    ids_modules_allowed = [module["id_module"] for module in modules if module["cruved"]["R"]]

    query = select(TMonitoringVisits)
    query = query.options(
        joinedload(TMonitoringVisits.module),
        joinedload(TMonitoringVisits.dataset).joinedload(TDatasets.acquisition_framework),
    ).where(TMonitoringVisits.id_module.in_(ids_modules_allowed))

    query = filter_params(TMonitoringVisits, query=query, params=params)
    specific_properties = (
        get_specific_properties(TMonitoringVisits, get_config(module_code), ObjectType.VISIT)
        if module_code
        else None
    )
    if sort_label == "observers":
        # Le tri porte sur une relation et non sur une colonne :
        # Tri par nom du premier observateur de chaque visite, via une sous-requête
        # scalaire corrélée afin de ne pas multiplier les lignes (une ligne par visite).
        # un ORDER BY direct sur une relation génère un produit cartésien (SAWarning "cartesian product")
        # et une requête très lente (ex : tri des visites par "observers").
        observers_name = (
            select(func.min(User.nom_complet))
            .select_from(cor_visit_observer)
            .join(User, User.id_role == cor_visit_observer.c.id_role)
            .where(cor_visit_observer.c.id_base_visit == TMonitoringVisits.id_base_visit)
            .scalar_subquery()
        )
        if sort_dir == "desc":
            observers_name = desc(observers_name)
        query = query.order_by(nulls_last(observers_name))
    else:
        query = sort(
            model=TMonitoringVisits,
            query=query,
            sort=sort_label,
            sort_dir=sort_dir,
            specific_properties=specific_properties,
        )
    if module_code:
        query = query.where(
            TMonitoringVisits.module.has(TMonitoringModules.module_code == module_code)
        )
    query_allowed = query
    for module in modules:
        if module["id_module"] in ids_modules_allowed:
            query_allowed = TMonitoringVisits.filter_by_readable(
                query=query_allowed, module_code=module["module_code"], object_code=OBJECT_CODE
            )
    return paginate_scope(
        query=query_allowed,
        schema=MonitoringVisitsSchema,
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


@blueprint_api.route("/<string:module_code>/visits/<int:id>", methods=["GET"])
@permissions.check_cruved_scope("R", get_scope=True, object_code="MONITORINGS_VISITES")
def get_visit_by_id(scope, module_code, id):

    visit = db.get_or_404(TMonitoringVisits, id)
    if not visit.has_instance_permission(scope=scope):
        raise Forbidden(f"User {g.current_user} cannot read visit {visit.id_base_visit}")
    schema = add_specific_attributes(MonitoringVisitsSchemaCruved, ObjectType.VISIT, module_code)

    data = schema(exclude=("module",)).dump(visit)

    return data


def create_or_update_visit(post_data: dict, action: str, module_code: str = "generic"):
    """
    Create or update a visit.

    :param post_data: dict containing data to create or update a visit
    :param module_code: str, module code, default is "generic"
    :return: dict, serialized visit
    """
    config = get_config(module_code)
    # print(config, "config", module_code, "module_code")
    process_data = process_json_data_for_db_upsert(config, post_data, ObjectType.VISIT)

    with db.session.begin_nested():
        try:
            visit = MonitoringVisitsSchema(unknown=EXCLUDE).load(process_data)
        except Exception as e:
            # TODO REMOVE DEV MODE
            print(e.__dict__)
            raise e
        db.session.add(visit)
        db.session.flush()
        schema = add_specific_attributes(MonitoringVisitsSchema, ObjectType.VISIT, module_code)
        ret = schema(exclude=("module",)).dump(visit)
        if ret["entity_cruved"]["object"][action]["status"] == False:
            raise Forbidden(
                MessageServiceMonitoring().getMessage(
                    ret["entity_cruved"]["object"][action]["reason"], "Visite", "Observation"
                )
            )

    db.session.commit()

    return ret
