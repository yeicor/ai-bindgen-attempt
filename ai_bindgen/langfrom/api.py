from dataclasses import dataclass
from pathlib import Path

from typing import Optional, Tuple, List
import logging
from typing_extensions import Dict

logger = logging.getLogger(__name__)


class LangFrom:
    """Main class that analyzes source code to extract API information."""

    def find_dependency_trees(self) -> Dict[Path, list[Path]]:
        """Find dependencies between API files returning a tree structure."""
        raise NotImplementedError

    def file_processing_order(self) -> list[Tuple[Path, Optional[Path]]]:
        """Return a list of API files sorted in the order they should be processed, along with how the latest file within that order that has to be processed before each file."""
        # Process the dependency tree from the leaves up
        # To do this, we simply order the files topologically and process them backwards (i.e. leaves first)
        # The ordering is done breath-first to help parallelism in future (helps avoid dependencies between neighbors)
        logger.info("Analyzing dependency tree...")
        dependency_tree = self.find_dependency_trees()

        logger.info(
            f"Sorting dependency tree with {len(dependency_tree)} API files: {list(dependency_tree.items())[0:3]}{'...' if len(dependency_tree) > 3 else ''}"
        )
        topo_sorted_files: List[Path] = (
            []
        )  # In breath-first topological order for higher parallelism (though not guaranteed)
        updateable_deps = {k: set(v) for k, v in dependency_tree.items()}
        while updateable_deps:
            # Find all files with no remaining dependencies
            no_deps = [k for k, v in updateable_deps.items() if not v]
            logger.debug(
                f"Out of {len(updateable_deps)} files, found {len(no_deps)} with no remaining dependencies: {no_deps[0:3]}{'...' if len(no_deps) > 3 else ''}"
            )
            if not no_deps:  # Find a cycle and break it arbitrarily
                cycle_start = next(iter(updateable_deps))
                cycle = [cycle_start]
                while True:
                    next_dep = next(iter(updateable_deps[cycle[-1]]))
                    if next_dep in cycle:
                        cycle_start_index = cycle.index(next_dep)
                        cycle.append(next_dep)
                        cycle = cycle[cycle_start_index:]
                        break
                    cycle.append(next_dep)
                logger.warning(
                    f"Cyclic dependency detected in files: {' -> '.join(str(p) for p in cycle)}. Breaking the cycle arbitrarily. This may cause step-by-step validation issues in generated code."
                )
                no_deps.append(cycle[0])
            topo_sorted_files.extend(no_deps)
            for k in no_deps:
                del updateable_deps[k]
            for v in updateable_deps.values():
                v.difference_update(no_deps)
        logger.info(
            f"Topological sort order: {topo_sorted_files[0:3]}{'...' if len(topo_sorted_files) > 3 else ''}"
        )

        # Now, for each file, find the latest file in the order that has to be processed before it
        # This helps with parallelism
        file_to_latest_dep: dict[Path, Optional[Path]] = {}
        file_index = {p: i for i, p in enumerate(topo_sorted_files)}
        for i, file in enumerate(topo_sorted_files):
            deps = dependency_tree.get(file, [])
            latest_dep = None
            latest_index = -1
            for dep in deps:
                if (
                    dep in file_index
                    and file_index[dep] < i
                    and file_index[dep] > latest_index
                ):
                    latest_dep = dep
                    latest_index = file_index[dep]
            file_to_latest_dep[file] = latest_dep

        # Sanity check: all latest dep should appear before the file itself
        for i, file in enumerate(topo_sorted_files):
            latest_dep = file_to_latest_dep[file]
            if latest_dep is not None and file_index[latest_dep] >= i:
                raise ValueError(
                    f"Latest dependency {latest_dep} for file {file} appears after the file itself in the processing order (cycle detected?)"
                )

        return [(file, file_to_latest_dep[file]) for file in topo_sorted_files]


@dataclass
class LangFromConfig:
    """Configuration for the source language analysis."""

    api_files: List[Path]
    """List of API files to generate bindings for (e.g. C++ headers). If it is a directory, all files in it will be processed (not recursive)."""

    enabled: bool = True
    """Whether to enable this source language analysis (useful for automated CLI)."""

    def to_lang_from(self) -> LangFrom:
        raise NotImplementedError

    def files(self) -> List[Path]:
        """Return list of API files to process."""
        all_files: List[Path] = []
        for path in self.api_files:
            if path.is_file():
                all_files.append(path)
            elif path.is_dir():
                all_files.extend([p for p in path.iterdir() if p.is_file()])
            else:
                raise ValueError(
                    f"API file path {path} is neither a file nor a directory."
                )
        if not all_files:
            raise ValueError("No API files found to process.")
        return all_files
