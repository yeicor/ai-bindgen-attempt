from dataclasses import dataclass
from mininterface._lib.auxiliary import Optional
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
from typing_extensions import List, Set
import clang.cindex
import logging
from pathlib import Path
from re import Pattern
from ai_bindgen.langfrom.api import DependencyForest, LangFrom, LangFromConfig
import shlex
import re

logger = logging.getLogger(__name__)


class PathListSortedByIncludes(List[Path]):
    """
    A list of Path objects sorted by the number of #include statements in each file.
    Uses simple string matching for speed instead of proper clang usage.
    """

    @classmethod
    def count_includes(cls, path: Path) -> int:
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as f:
                return sum(
                    1 for line in f if line.strip().startswith("#include")
                )
        except Exception:
            return 0

    def __init__(self, paths: List[Path]):
        sorted_paths = sorted(paths, key=self.count_includes)
        super().__init__(sorted_paths)

    def insert_sorted(self, path: Path):
        """Insert a path into the list, keeping it sorted by #include count using binary search."""
        new_count = self.count_includes(path)
        left, right = 0, len(self)
        while left < right:
            mid = (left + right) // 2
            mid_count = self.count_includes(self[mid])
            if new_count < mid_count:
                right = mid
            else:
                left = mid + 1
        self.insert(left, path)

    def remove_smallest(self) -> Path:
        """Remove and return the path with the smallest number of #include statements."""
        if not self:
            raise IndexError(
                "remove_smallest from empty PathListSortedByIncludes"
            )
        return self.pop(0)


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

    def find_dependency_trees(self, dependency_forest: DependencyForest):
        dependency_forest.length_hint = len(self.api_files)
        # Heuristic: start with smallest files first, as they are more likely to be leaf nodes
        pending_files = PathListSortedByIncludes(
            [p.resolve() for p in self.api_files]
        )
        processed_files = set()
        with tqdm(
            total=len(pending_files),
            desc="Finding C++ header dependencies",
            position=0,
        ) as pbar:
            with logging_redirect_tqdm():
                while pending_files:
                    header_path = pending_files.remove_smallest().resolve()
                    pbar.update()
                    if header_path in processed_files:
                        continue  # Already processed
                    processed_files.add(header_path)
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

                    includes: Set[Path] = set()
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
                        if inc_path not in processed_files:
                            if inc_path not in pending_files:
                                pending_files.insert_sorted(inc_path)
                                pbar.total += 1  # Account for newly added file
                                dependency_forest.length_hint += 1
                                pbar.refresh()
                    logger.debug(
                        "Publishing dependencies for "
                        + str(header_path)
                        + ": "
                        + str(includes)
                        + " includes."
                    )
                    dependency_forest.add(header_path, includes)

        pbar.close()
        dependency_forest.mark_completed()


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
