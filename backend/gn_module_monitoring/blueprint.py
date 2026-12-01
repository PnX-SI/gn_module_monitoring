"""
blueprint
charge les routes présentes dans le dossier route
"""

import json
import logging
from pathlib import Path

import click
from flask import Blueprint, current_app, g, request
from sqlalchemy.orm import joinedload
from sqlalchemy import select
from marshmallow import ValidationError

from geonature.utils.env import DB
from geonature.utils.config import config
from geonature.core.admin.admin import admin as flask_admin
from geonature.core.gn_permissions.models import TObjects
from geonature.core.gn_commons.models.base import TModules

from gn_module_monitoring import MODULE_CODE, EXTENSION_CODE
from gn_module_monitoring.constants import PERMISSION_OBJECT_CODES
from gn_module_monitoring.monitoring.admin import BibTypeSiteView
from gn_module_monitoring.command.cmd import commands  # noqa: E402
from gn_module_monitoring.tools.stores import BaseStore
from gn_module_monitoring.tools.widgets import BaseWidget
from gn_module_monitoring.utils.module import list_available_modules

log = logging.getLogger()

blueprint = Blueprint(
    "monitorings", __name__, template_folder=current_app.config["MEDIA_FOLDER"] + "/monitorings"
)

# Blueprint de la nouvelle API, imbriqué dans `blueprint` (les routes legacy sont dans blueprint_legacy)
blueprint_api = Blueprint("api", __name__, url_prefix="/refacto")


@blueprint.record
def init_monitoring(state):
    # La valeur par défaut de SUB_MODULES_CONFIG_DIRS utilise MEDIA_FOLDER, or la config
    # monitoring ne peut pas importer la config GeoNature sans dépendance circulaire, d’où setdefault ici:
    current_app.config["MONITORINGS"].setdefault(
        "SUB_MODULES_CONFIG_DIRS",
        [
            str(Path(__file__).resolve().parents[2] / "contrib"),
            str(Path(current_app.config["MEDIA_FOLDER"]) / "monitorings"),
        ],
    )
    current_app.extensions[EXTENSION_CODE] = {
        "available_modules": list_available_modules(),  # all sub-modules, installed or not
        "loaded_modules": {},  # loaded monitoring modules, loaded when requested
    }


@blueprint.teardown_request
def clear_current_module(exc=None):
    g.pop("current_module", None)
    g.pop("current_object", None)


@blueprint.before_request
def set_current_module():
    values = {**request.view_args, **request.args} if request.view_args else {**request.args}

    # recherche du sous-module courant
    requested_module_code = (
        values.get("module_code") or values.get("module_context") or MODULE_CODE
    )
    if requested_module_code == "generic":
        requested_module_code = "MONITORINGS"

    current_module = DB.first_or_404(
        statement=select(TModules)
        .options(joinedload(TModules.objects))
        .where(TModules.module_code == requested_module_code),
        description=f"No module with code {requested_module_code} ",
    )
    g.current_module = current_module

    # recherche de l'object de permission courant
    object_type = values.get("object_type")

    if object_type:
        requested_permission_object_code = PERMISSION_OBJECT_CODES.get(object_type)

        if requested_permission_object_code is None:
            # error ?
            return

        # Test si l'object de permission existe
        requested_permission_object = DB.first_or_404(
            statement=select(TObjects).where(
                TObjects.code_object == requested_permission_object_code
            ),
            description=f"No permission object with code {requested_permission_object_code} ",
        )
        # si l'object de permission est associé au module => il devient l'objet courant
        # - sinon se sera 'ALL' par defaut
        for module_perm_object in current_module.objects:
            if module_perm_object == requested_permission_object:
                g.current_object = requested_permission_object
                return


import gn_module_monitoring.routes.config
import gn_module_monitoring.routes.data_utils
import gn_module_monitoring.routes.monitoring
import gn_module_monitoring.routes.modules
import gn_module_monitoring.routes.sites_groups
import gn_module_monitoring.routes.site
import gn_module_monitoring.routes.visit
import gn_module_monitoring.routes.observations
import gn_module_monitoring.routes.obs_detail
import gn_module_monitoring.routes.individuals
import gn_module_monitoring.routes.markings

blueprint.register_blueprint(blueprint_api)

blueprint.cli.short_help = "Commandes pour l" "administration du module MONITORINGS"
for cmd in commands:
    blueprint.cli.add_command(cmd)

flask_admin.add_view(BibTypeSiteView(DB, name="Types de site", category="Monitorings"))
