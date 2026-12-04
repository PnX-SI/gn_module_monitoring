import json, os

from jinja2.utils import markupsafe


def json_formatter(view, context, model, name):
    """Prettify JSON data in flask admin lists"""
    value = getattr(model, name)
    json_value = json.dumps(value, ensure_ascii=False, indent=2)
    return markupsafe.Markup("<pre style='max-height: 500px;'>{}</pre>".format(json_value))


class MessageServiceMonitoring :

    instance = None
    messages = {
            "Monitoring.FunctionalPermission.ClosedAcquisitionFrame" :      "Cadre d'acquisition fermé",
            "Monitoring.FunctionalPermission.InactiveSite" :                "Site inactif",
            "Monitoring.FunctionalPermission.HasChildren" :                 "#entity_type# possède des #children_entity_type#",
            "Monitoring.FunctionalPermission.CannotBeModified" :            "#entity_type# ne peut pas subir de modifications",
            "Monitoring.FunctionalPermission.DefaultValue" :                "Raison inconnue"
    }

    def __new__(cls) :
        if (cls.instance == None) :
            cls.instance = super().__new__(cls)
        return cls.instance

    def getMessage(self, key, entity_type, children_entity_type = None) :
        if (key in MessageServiceMonitoring.messages) :
            value = MessageServiceMonitoring.messages[key]
            value = value.replace("#entity_type#", entity_type)
            if (children_entity_type != None) :
                value = value.replace("#children_entity_type#", children_entity_type)
            return value
        return "Message inconnu"
