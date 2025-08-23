from dataclasses import dataclass, field
from typing_extensions import Dict
import clang.cindex
import logging
from pathlib import Path

from ai_bindgen.langfrom.api import LangFrom, LangFromConfig

logger = logging.getLogger(__name__)


class LangFromCpp(LangFrom):
    """Analyzes C++ headers using libclang to extract basic info."""

    cfg: 'LangFromCppConfig'
    """Configuration for C++ analysis."""
    index: clang.cindex.Index
    """Clang index for parsing."""

    def __init__(self, config: 'LangFromCppConfig'):
        self.cfg = config
        self.index = clang.cindex.Index.create()

    def find_dependency_trees(self, api_files: list[Path]) -> Dict[Path, list[Path]]:
        """Find dependencies between headers returning a tree structure."""
        dependency_tree = {p: [] for p in api_files}

        for header_path in api_files:
            tu = self.index.parse(str(header_path), args=self.cfg.clang_args)
            includes = [inc.include.name for inc in tu.get_includes() if inc.include]
            dependency_tree[header_path] = includes

        return dependency_tree

    def diagnostics(self, file: Path) -> list[str]:
        """Return list of diagnostics for a given file."""
        try:
            tu = self.index.parse(str(file), args=self.cfg.clang_args)
            return [str(diag) for diag in tu.diagnostics]
        except Exception as e:
            logger.error(f"Error parsing {file}: {e}")
            return [f"Error parsing {file}: {e}"]


@dataclass
class LangFromCppConfig(LangFromConfig):
    """Configuration for C++ analysis."""

    clang_args: list[str] = field(default_factory=lambda: [])
    """Additional clang arguments."""

    def to_lang_from(self) -> LangFromCpp:
        return LangFromCpp(self)
