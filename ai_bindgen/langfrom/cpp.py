from dataclasses import dataclass
from enum import Enum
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
import pickle
import hashlib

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

    cfg: "LangFromCppConfig"
    """The original configuration object."""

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
        self.ignore_cache = getattr(config, "ignore_cache", False)
        self.cfg = config

    def _config_hash(self):
        relevant = (
            tuple(str(p) for p in self.api_files),
            (
                self.api_files_allowlist.pattern
                if self.api_files_allowlist
                else None
            ),
            (
                self.api_files_blocklist.pattern
                if self.api_files_blocklist
                else None
            ),
            tuple(self.clang_args),
        )
        return hashlib.sha256(repr(relevant).encode()).hexdigest()

    def find_dependency_trees(self, dependency_forest: DependencyForest):
        cache_path = None
        if self.cfg.cache_folder is not None:
            cache_path = (
                self.cfg.cache_folder
                / f"cpp_dependency_cache_{self._config_hash()}.pkl"
            )
            # Try to load cache
            if not self.ignore_cache and cache_path.exists():
                try:
                    with cache_path.open("rb") as f:
                        dependency_map = pickle.load(f)
                    logger.info("Restoring cached dependency_forest object")
                    for k, v in dependency_map.items():
                        dependency_forest.add(k, v)
                    dependency_forest.mark_completed()
                    return
                except Exception as e:
                    logger.warning(f"Failed to load cache: {e}")

            logger.info(
                f"No valid cpp dependency cache found at {cache_path}. Recomputing..."
            )

        self._find_dependency_trees(dependency_forest)

        # Save cache
        if cache_path is not None:
            try:
                with cache_path.open("wb") as f:
                    pickle.dump(dependency_forest.dependency_map, f)
                logger.info(f"Saved dependency cache to {cache_path}")
            except Exception as e:
                logger.warning(f"Failed to save cache: {e}")

    def _find_dependency_trees(self, dependency_forest: DependencyForest):
        dependency_forest.length_hint = len(self.api_files)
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
                    logger.debug(f"Checking header: {header_path}")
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
                    errors = list([str(d) for d in tu.diagnostics])
                    if self.cfg.errors == HandleErrorsOption.stop:
                        if errors:
                            raise RuntimeError(
                                f"Error parsing {header_path}: {errors}"
                            )
                    elif self.cfg.errors == HandleErrorsOption.log:
                        if errors:
                            logger.warning(
                                f"Error parsing {header_path}: {errors} (skipping header)"
                            )
                            continue

                    includes: Set[Path] = set()
                    for inc in tu.get_includes():
                        inc_path = Path(inc.include.name).resolve()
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
                                pbar.total += 1
                                dependency_forest.length_hint += 1
                                pbar.refresh()
                    logger.debug(
                        f"Saving dependencies for {header_path}: {includes}"
                    )
                    dependency_forest.add(header_path, includes)

        pbar.close()
        dependency_forest.mark_completed()


class HandleErrorsOption(Enum):
    log = "log"
    stop = "raise"
    ignore = "ignore"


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

    cache_folder: Optional[Path] = Path(".cpp_dep_cache/")
    """Specify a custom cache folder. Defaults to the folder of the current directory."""

    errors: HandleErrorsOption = HandleErrorsOption.log
    """How to handle errors when parsing files. Options are: 'log' (default) to log and continue, 'raise' to raise an exception, 'ignore' to silently ignore."""

    def to_lang_from(self) -> LangFromCpp:
        return LangFromCpp(self)
