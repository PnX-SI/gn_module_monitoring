from gn_module_monitoring.blueprint import blueprint_api

from gn_module_monitoring.modules import get_module


@blueprint_api.route("/<string:module_code>/config", methods=["GET"])
@blueprint_api.route("/config", defaults={"module_code": "generic"}, methods=["GET"])
def get_config(module_code):
    """
    route qui renvoie la config pour un module donné
    """
    return get_module(module_code).dump_config()
