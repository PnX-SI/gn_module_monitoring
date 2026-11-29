from gn_module_monitoring.command.imports.utils import destination_name
from sqlalchemy import select, exists
import sqlalchemy as sa


from geonature.utils.env import db
from geonature.core.gn_commons.models import TModules
from geonature.core.imports.models import (
    Destination,
)

# Monitoring destinations allow the empty value of single-valued nomenclature fields to be
# mapped to "no value" (left empty): protocol nomenclatures often have no "Non renseigné" value
ALLOW_NOMENCLATURE_NO_VALUE = True


def upsert_bib_destination(module_data: dict) -> Destination:
    """
    Ajoute ou met à jour une destination dans `bib_destinations`.

    Parameters
    ----------
    module_data : dict
        Données de la table gn_commons.t_modules du module à importer.

    Returns
    -------
    Destination
        L'objet Destination inséré ou mis à jour (SQLAlchemy model)
    """
    dest_exists = db.session.execute(
        exists().where(Destination.code == module_data["module_code"]).select()
    ).scalar()

    # If the destination already exists, update it
    if dest_exists:
        existing_destination = db.session.execute(
            select(Destination).filter_by(code=module_data["module_code"])
        ).scalar_one()

        data = {
            "label": module_data["module_label"],
            "table_name": f"t_imports_{module_data['module_code'].lower()}",
            "module_code": module_data["module_code"],
            # see ALLOW_NOMENCLATURE_NO_VALUE
            "allow_nomenclature_no_value": ALLOW_NOMENCLATURE_NO_VALUE,
        }
        for key, value in data.items():
            setattr(existing_destination, key, value)
        db.session.flush()
        return existing_destination

    # else, create a new destination
    module_monitoring_code = db.session.execute(
        select(TModules).filter_by(module_code=module_data["module_code"])
    ).scalar_one()
    destination_data = {
        "id_module": module_monitoring_code.id_module,
        "code": module_data["module_code"],
        "label": destination_name(module_data["module_label"]),
        "table_name": f"t_imports_{module_data['module_code'].lower()}",
        "active": True,
        "allow_nomenclature_no_value": ALLOW_NOMENCLATURE_NO_VALUE,
    }
    destination = Destination(**destination_data)
    db.session.add(destination)
    db.session.flush()
    return destination
