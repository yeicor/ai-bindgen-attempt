from dataclasses import dataclass
from mininterface._lib.auxiliary import Optional
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
from typing_extensions import Dict, List
import clang.cindex
import logging
from pathlib import Path
from re import Pattern
from ai_bindgen.langfrom.api import LangFrom, LangFromConfig
import shlex
import re

logger = logging.getLogger(__name__)


class LangFromCpp(LangFrom):
    """Analyzes C++ headers using libclang to extract basic info."""

    api_files: List[Path]
    """List of API files to analyze."""

    api_files_allowlist: Optional[Pattern]
    """Regex pattern to only include certain files when discovering dependencies for the given api_files (e.g. only headers in the same api_files directory)."""

    api_files_blocklist: Optional[Pattern]
    """Regex pattern to exclude certain files when discovering dependencies for the given api_files (e.g. exclude system headers)."""

    clang_args: List[str]
    """Additional clang arguments."""

    index: clang.cindex.Index
    """Clang index for parsing."""

    def __init__(self, config: "LangFromCppConfig"):
        self.api_files = config.files()
        self.api_files_allowlist = (
            re.compile(config.api_files_allowlist)
            if config.api_files_allowlist
            else None
        )
        self.api_files_blocklist = (
            re.compile(config.api_files_blocklist)
            if config.api_files_blocklist
            else None
        )
        self.clang_args = shlex.split(config.clang_args)
        self.index = clang.cindex.Index.create()

    def find_dependency_trees(self) -> Dict[Path, list[Path]]:
        """Find dependencies between headers returning a tree structure."""
        dependency_tree = {}
        pending_files = set(self.api_files)
        with tqdm(
            total=len(pending_files), desc="Finding C++ header dependencies"
        ) as pbar:
            with logging_redirect_tqdm():
                while pending_files:
                    header_path = pending_files.pop().resolve()
                    pbar.update()
                    if header_path in dependency_tree:
                        continue  # Already processed
                    tu = self.index.parse(
                        str(header_path),
                        args=self.clang_args,
                        options=clang.cindex.TranslationUnit.PARSE_INCOMPLETE
                        | clang.cindex.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES,
                    )

                    # Check for parsing errors
                    errors = list(
                        [
                            str(d)
                            for d in tu.diagnostics
                            # if d.severity == clang.cindex.Diagnostic.Error
                        ]
                    )
                    if errors:
                        logger.warning(
                            f"Error parsing {header_path}: {errors} (skipping header)"
                        )
                        continue

                    includes = set()
                    for inc in tu.get_includes():
                        inc_path = Path(
                            inc.include.name
                        ).resolve()  # Absolute path for matching
                        logger.debug(
                            f"Filtering {header_path}'s include: {inc_path}"
                        )
                        if (
                            self.api_files_allowlist
                            and not self.api_files_allowlist.search(
                                str(inc_path)
                            )
                        ):
                            logger.debug(
                                f"Excluding {inc_path} since it does not match allowlist"
                            )
                            continue
                        if (
                            self.api_files_blocklist
                            and self.api_files_blocklist.search(str(inc_path))
                        ):
                            logger.debug(
                                f"Excluding {inc_path} since it matches blocklist"
                            )
                            continue
                        includes.add(inc_path)
                        if inc_path not in dependency_tree:
                            if pending_files.add(inc_path):
                                pbar.total += 1  # Account for newly added file
                    dependency_tree[header_path] = list(includes)
            pbar.close()

        # TODO: Cache to disk
        return dependency_tree


@dataclass
class LangFromCppConfig(LangFromConfig):
    """Configuration for C++ analysis."""

    clang_args: str = ""
    """Additional clang arguments.

    CLI note: to avoid clashing with other arguments, you must start with a space or use the = sign."""

    api_files_allowlist: Optional[str] = None
    """Regex pattern to only include certain files when discovering dependencies for the given api_files (e.g. only headers in the same api_files directory)."""

    api_files_blocklist: Optional[str] = None
    """Regex pattern to exclude certain files when discovering dependencies for the given api_files (e.g. exclude system headers)."""

    def to_lang_from(self) -> LangFromCpp:
        return LangFromCpp(self)
