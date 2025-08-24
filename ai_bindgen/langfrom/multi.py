from typing import List
from ai_bindgen.langfrom.api import DependencyForest, LangFrom


class LangFromMultiple(LangFrom):
    """Combines multiple LangFrom instances into one."""

    langs: List[LangFrom]
    """List of LangFrom instances to combine."""

    def __init__(self, lang_froms: List[LangFrom]):
        self.langs = lang_froms

    def find_dependency_trees(self, dependency_forest: DependencyForest):
        for lang in self.langs:
            lang.find_dependency_trees(dependency_forest)
