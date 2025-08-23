from pathlib import Path
from typing import List
from typing_extensions import Dict
from ai_bindgen.langfrom.api import LangFrom


class LangFromMultiple(LangFrom):
    """Combines multiple LangFrom instances into one."""

    langs: List[LangFrom]
    """List of LangFrom instances to combine."""

    def __init__(self, lang_froms: List[LangFrom]):
        self.langs = lang_froms

    def find_dependency_trees(self) -> Dict[Path, list[Path]]:
        combined_tree = {}
        for lang_from in self.langs:
            tree = lang_from.find_dependency_trees()
            combined_tree.update(tree)
        return combined_tree
