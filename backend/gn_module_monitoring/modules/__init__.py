from collections import UserDict
from copy import deepcopy
import json

import sqlalchemy as sa
from flask import current_app
from marshmallow import ValidationError
from werkzeug.exceptions import NotFound

from geonature.core.gn_monitoring.models import BibTypeSite
from geonature.utils.env import db
from pypnusershub.db.models import UserList

from gn_module_monitoring import EXTENSION_CODE, MODULE_CODE
from gn_module_monitoring.tools.utils import schema_context
from gn_module_monitoring.config.utils import monitoring_module_config_path
from gn_module_monitoring.config.module import ModuleConfigSchema
from gn_module_monitoring.config.nomenclature import (
    NomenclaturesDefinitionSchema,
    load_module_nomenclatures,
)
from gn_module_monitoring.monitoring.models import TMonitoringModules
from gn_module_monitoring.config.utils import (
    get_monitorings_path,
    is_module_configured,
)
from gn_module_monitoring.tools.stores import NomenclatureStore
from gn_module_monitoring.modules.entities import ENTITY_MAP


def get_substitutions(module):
    substitutions = {
        f"__MODULE.{attr.upper()}": getattr(module, attr)
        for attr in [
            "module_code",
            "id_list_taxonomy",
            "id_list_observer",
            "b_synthese",
            "b_draw_sites_group",
            "taxonomy_display_field_name",
            "id_module",
            "cd_nom",
        ]
    }
    if module.id_list_observer:
        substitutions["__MODULE.CODE_OBSERVERS_LIST"] = db.session.execute(
            sa.select(UserList.code_liste).where(UserList.id_liste == module.id_list_observer)
        ).scalar_one()
    else:
        substitutions["__MODULE.CODE_OBSERVERS_LIST"] = current_app.config["MONITORINGS"][
            "CODE_OBSERVERS_LIST"
        ]
    substitutions["__MONITORINGS_PATH"] = get_monitorings_path()
    substitutions["__MODULE.IDS_TYPE_SITE"] = [
        {"id_nomenclature_type_site": t.id_nomenclature_type_site} for t in module.types_site
    ]
    return substitutions


def get_tree_entities(tree: dict):
    """
    Retourne la liste des objets du sous-module (sites, visites, observations...)
    pour lesquels des données spécifiques sont stockées, en parcourant
    l'arbre des objets défini dans la configuration.
    """

    def iter_tree(tree):
        for object_type, children in (tree or {}).items():
            yield object_type
            if children is not None:
                yield from iter_tree(children)

    object_types = ["module"]
    for object_type in iter_tree(tree):
        if object_type not in object_types:
            object_types.append(object_type)

    return object_types


class MonitoringModule(UserDict):
    @property
    def entities_list(self):
        return get_tree_entities(self["tree"])

    @property
    def config_dir(self):
        return monitoring_module_config_path(self.module_code)

    def get_config(self):
        if self.module_code == "generic":
            config = {
                "tree": {
                    "module": {
                        "sites_group": {"site": {"visit": None}},
                        "site": {"visit": None},
                    },
                }
            }
        else:
            config_path = self.config_dir / "config.json"
            config = json.loads(config_path.read_text())
        return self.config_schema.load(config)

    def get_entity_config(self, entity):
        kwargs = {}
        if self.module_code == "generic":
            config = {}
            kwargs["partial"] = True
        else:
            config_path = self.config_dir / f"{entity}.json"
            if config_path.is_file():
                config = json.loads(config_path.read_text())
            else:
                config = {}
        return ENTITY_MAP[entity](self, config, **kwargs)

    def __init__(self, module_code):
        self.module_code = module_code
        self.config_schema = ModuleConfigSchema()
        with schema_context(module=self):
            super().__init__(self.config_schema.load(self.get_config()))
            if module_code == "generic":
                self.nomenclatures = NomenclaturesDefinitionSchema().load({})
                self.module = TMonitoringModules(module_code="generic", b_synthese=False)
                self.module.types_site = db.session.scalars(sa.select(BibTypeSite)).unique().all()
                self["configured"] = True  # overwise the frontend refuse to let use edit sites
            else:
                self.nomenclatures = load_module_nomenclatures(module_code)
                self.module = db.session.execute(
                    sa.select(TMonitoringModules).where(
                        TMonitoringModules.module_code == module_code
                    )
                ).scalar_one_or_none()
                if self.module is None:
                    # Module non installé : instance transitoire, non ajoutée à la session
                    self.module = TMonitoringModules(module_code=module_code)
                self["configured"] = is_module_configured(self.module)
            self.substitutions = get_substitutions(self.module)
            self.entities = {}
            for entity in self.entities_list:
                try:
                    self.entities[entity] = self.get_entity_config(entity)
                except ValidationError as e:
                    raise ValidationError({"entities": {entity: e.messages_dict}})

    def collect_nomenclatures(self):
        """
        Retourne les types de nomenclature (mnémonique) à précharger côté frontend,
        à partir des stores de nomenclature de tous les champs des entités.
        """
        types = ["TYPE_MEDIA"]  # FIXME: retro-compat?
        for entity in self.entities.values():
            for field in entity.data["fields"].values():
                store = field["store"]
                if isinstance(store, NomenclatureStore):
                    types.append(store["nomenclature_type"])
        return list(dict.fromkeys(types))

    def dump_config(self):
        """
        Retourne la config telle qu’attendue par le frontend.
        """

        module_config = self.config_schema.dump(self)
        for entity in self.entities:
            module_config[entity] = self.entities[entity].dump_config()

        module_config["custom"] = self.substitutions

        module_config.setdefault("data", {})["nomenclature"] = self.collect_nomenclatures()

        return module_config


def get_module(module_code):
    if module_code not in current_app.extensions[EXTENSION_CODE]["loaded_modules"]:
        current_app.extensions[EXTENSION_CODE]["loaded_modules"][module_code] = MonitoringModule(
            module_code
        )
    return current_app.extensions[EXTENSION_CODE]["loaded_modules"][module_code]


def invalidate_module(module_code):
    """
    Retire le module du cache de `get_module` : à appeler après toute écriture de sa configuration
    ou de sa ligne `t_modules` (installation, mise à jour du protocole, PATCH du module, tests).
    Les substitutions (`__MODULE.ID_LIST_TAXONOMY`, ...) sont recalculées à l'appel suivant.
    """
    if module_code == MODULE_CODE:
        module_code = "generic"
    current_app.extensions[EXTENSION_CODE]["loaded_modules"].pop(module_code, None)


def get_entity_or_404(module_code, object_type):
    """
    Entité `object_type` de la configuration du module (ou générique si `module_code` est vide).
    Renvoie une erreur 404 si l’entité ne fait pas partie de l’arbre du module.
    """
    if module_code is None or module_code == MODULE_CODE:
        module_code = "generic"
    entities = get_module(module_code).entities
    if object_type not in entities:
        raise NotFound(f"L'entité '{object_type}' n'existe pas pour le module '{module_code}'.")
    return entities[object_type]
