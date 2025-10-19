# C++ origin analysis using clang.cindex (libclang) for perfect dependency extraction.
from __future__ import annotations
import os
from pathlib import Path
from collections import defaultdict
import logging
from typing import NoReturn
from typing_extensions import override
import clang.cindex  # pyright: ignore[reportMissingTypeStubs]

from ai_bindgen.origin.api_result import CodeChunkFile, Dependency, OriginAnalysis
from ai_bindgen.origin.api import OriginConfig
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm

logger = logging.getLogger(__name__)

class CppOriginConfig(OriginConfig):
    """C++ origin analysis using libclang."""

    include_dirs: list[str] = []
    """List of include directories to consider when resolving includes."""

    cli_args: list[str] = []
    """Additional CLI arguments to pass to clang for parsing."""

    allowlist: list[str] | None = None
    """List of regex patterns; only files matching at least one are considered. If None, all files are allowed."""

    blacklist: list[str] | None = None
    """List of regex patterns; files matching any are excluded. Applied after allowlist."""

    @override
    def _run_analysis(self) -> OriginAnalysis:
        # Normalize include_dirs
        include_dirs = [os.path.realpath(p) for p in self.include_dirs]

        # Resolve input paths: if relative, try to resolve to any include_dir
        def resolve_input_path(p: str) -> str:
            if os.path.exists(p):
                return os.path.realpath(p)
            for inc_dir in include_dirs:
                candidate = os.path.realpath(os.path.join(inc_dir, p))
                if os.path.exists(candidate):
                    return candidate
            raise FileNotFoundError(f"Input path '{p}' does not exist and is not found relative to any include_dir.")

        input_paths = [resolve_input_path(p) for p in self.inputs]

        # Discover all files in input paths (let C++ figure out which are relevant)
        def discover_files(paths: list[str]) -> set[str]:
            files: set[str] = set()
            for p in paths:
                if os.path.isfile(p):
                    files.add(os.path.realpath(p))
                elif os.path.isdir(p):
                    for root, _, filenames in os.walk(p): # Recursively walk directories
                        for f in filenames:
                            files.add(os.path.realpath(os.path.join(root, f)))
            return files

        all_files = discover_files(input_paths)
        if not all_files:
            raise RuntimeError("No C/C++ source/header files found in the specified inputs.")

        # Compile allow/blacklist regexes
        import re
        allow_re = [re.compile(r) for r in (self.allowlist or [])]
        blacklist_re = [re.compile(r) for r in (self.blacklist or [])]
        def is_relevant(path: str) -> bool:
            if allow_re and not any(r.search(path) for r in allow_re):
                return False
            if blacklist_re and any(r.search(path) for r in blacklist_re):
                return False
            return True

        relevant_files = [f for f in all_files if is_relevant(f)]
        if not relevant_files:
            raise RuntimeError("No relevant files after applying allowlist/blacklist.")

        # Prepare clang args
        clang_args: list[str] = []
        for d in include_dirs:
            clang_args.append(f"-I{d}")
        if self.cli_args:
            clang_args.extend(self.cli_args)

        # Setup clang index
        index = clang.cindex.Index.create()

        # Build dependency graph: file -> set of included files (absolute paths)
        dep_graph: dict[str, set[str]] = defaultdict(set)

        # Helper to resolve includes using clang's preprocessing, recursively discover dependencies
        def discover_dependencies(file_path: str, visited: set[str], context_args: list[str], stack: list[str], pbar: tqdm[NoReturn]) -> bool:
            if file_path in stack:
                # Cycle detected!
                cycle_path = stack + [file_path]
                logger.warning(f"Cycle detected in dependencies: {' -> '.join(cycle_path)}. Skipping further recursion to avoid cycle.")
                return False
            if file_path in visited:
                return False
            visited.add(file_path)
            stack.append(file_path)
            pbar.set_postfix_str(os.path.basename(file_path))
            _ = pbar.update(1)
            try:
                tu = index.parse(  # pyright: ignore[reportUnknownMemberType]
                    file_path,
                    args=context_args,
                    options=clang.cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD
                )
                for inc in tu.get_includes():  # pyright: ignore[reportUnknownVariableType]
                    inc_path = os.path.realpath(str(inc.include))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
                    # Only add if passes allow/blacklist
                    if is_relevant(inc_path):
                        # Recursively discover dependencies for this include
                        if discover_dependencies(inc_path, visited, context_args, stack, pbar):
                            dep_graph[file_path].add(inc_path)
                return True
            except Exception as e:
                logger.warning(f"Failed to parse {file_path} with clang: {e}")
                return False
            finally:
                _ = stack.pop()

        # Start recursive dependency discovery for each relevant file
        visited: set[str] = set()
        with tqdm(total=None, desc="Discovering dependencies", unit="files") as pbar:
            with logging_redirect_tqdm():
                for file_path in relevant_files:
                    _ = discover_dependencies(file_path, visited, clang_args, [], pbar)

        # Build Dependency/CodeChunkFile objects
        def short_id(path: str) -> str:
            # Try to relativize to each include_dir; pick shortest relative path not using '..'
            candidates: list[str] = []
            for inc_dir in include_dirs:
                try:
                    rel = os.path.relpath(path, inc_dir)
                    if not rel.startswith(".."):
                        candidates.append(rel.replace("\\", "/"))
                except Exception:
                    continue
            if candidates:
                return min(candidates, key=len)
            return os.path.abspath(path).replace("\\", "/")

        file_objs: dict[str, Dependency] = {}
        dep_graph_keys = set(dep_graph.keys())
        for node in dep_graph_keys:
            id = short_id(node)
            file_objs[node] = Dependency(id=id, chunks=frozenset([CodeChunkFile(id=id, _path=Path(node))]))

        dependencies_cc: dict[Dependency, frozenset[Dependency]] = {}
        for node in dep_graph_keys:
            node_obj = file_objs[node]
            deps_objs = frozenset(file_objs[dep] for dep in dep_graph.get(node, set()) if dep in file_objs and dep != node)
            dependencies_cc[node_obj] = deps_objs

        return OriginAnalysis(dependencies=dependencies_cc)
