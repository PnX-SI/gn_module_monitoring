import json, os

from jinja2.utils import markupsafe

from gn_module_monitoring.monitoring.translation import TranslationService


def json_formatter(view, context, model, name):
    """Prettify JSON data in flask admin lists"""
    value = getattr(model, name)
    json_value = json.dumps(value, ensure_ascii=False, indent=2)
    return markupsafe.Markup("<pre style='max-height: 500px;'>{}</pre>".format(json_value))


class TranslationServiceMonitoring(TranslationService) :

    instance = None

    def __new__(cls) :
        if (cls.instance == None) :
            cls.instance = super().__new__(cls)
        return cls.instance

    def __init__(self) :
        TranslationService.__init__(self,  os.path.join(os.path.dirname(__file__), "..", "..", "..", "frontend/assets/i18n"))
