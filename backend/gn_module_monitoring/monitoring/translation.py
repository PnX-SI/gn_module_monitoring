import json
import os

class TranslationService:

    def __init__(self, path):
        self.translations = {}
        self.path = path
        self.load_translations()

    def load_translations(self):
        translation_dir = self.path
        

        for lang in ["fr", "en"]:
            path = os.path.join(translation_dir, f"{lang}.json")

            with open(path, "r", encoding="utf-8") as file:
                self.translations[lang] = json.load(file)

    def translate(self, key, lang="fr", **kwargs):
        translation = self.translations.get(lang, {})

        for part in key.split("."):
            translation = translation.get(part, {})

        if not isinstance(translation, str):
            return key

        return translation.format(**kwargs)
