import os
from pathlib import Path

from flask import current_app

from gn_module_monitoring.modules.repositories import get_modules


def find_sub_modules():
    """
    Liste les sous-modules présents dans les dossiers SUB_MODULES_CONFIG_DIRS
    (un sous-dossier contenant un fichier module.json est un sous-module).

    :return: dict {module_code: path du dossier du module}
    :rtype: dict[str, Path]
    """
    modules = {}
    for config_dir in current_app.config["MONITORINGS"]["SUB_MODULES_CONFIG_DIRS"]:
        for root, dirs, files in os.walk(config_dir, followlinks=True):
            for d in dirs:
                module_path = Path(root) / d
                if d not in modules and (module_path / "module.json").is_file():
                    modules[d] = module_path
            break
    return modules


def list_available_modules():
    """
    Liste tous les sous-modules disponibles, installés ou non.

    :return: dict {module_code: {"path": Path, "installed": bool}}
    :rtype: dict[str, dict]
    """
    installed_codes = {module.module_code for module in get_modules()}
    return {
        module_code: {"path": path, "installed": module_code in installed_codes}
        for module_code, path in find_sub_modules().items()
    }
