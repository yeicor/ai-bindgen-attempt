from dataclasses import dataclass
from pathlib import Path

from typing import Optional, Tuple, List
import logging
from typing_extensions import Dict

logger = logging.getLogger(__name__)

class LangFrom:
    """Main class that analyzes source code to extract API information."""

    def find_dependency_trees(self, api_files: list[Path]) -> Dict[Path, list[Path]]:
        """Find dependencies between API files returning a tree structure."""
        raise NotImplementedError

    def file_processing_order(self, api_files: list[Path]) -> list[Tuple[Path, Optional[Path]]]:
        """Return a list of API files sorted in the order they should be processed, along with how the latest file within that order that has to be processed before each file."""
        # Process the dependency tree from the leaves up
        # To do this, we simply order the files topologically and process them backwards (i.e. leaves first)
        # The ordering is done breath-first to help parallelism in future (helps avoid dependencies between neighbors)
        topo_sorted_files: List[Path] = []
        logger.info("Analyzing dependency tree...")
        dependency_tree = self.find_dependency_trees(api_files)
        logger.info(f"Dependency tree has {len(dependency_tree)} API files.")

        visited = set()
        while len(visited) < len(dependency_tree):
            # Find all nodes with no unvisited dependencies
            to_visit = [Path(p) for p, deps in dependency_tree.items() if p not in visited and all(d in visited for d in deps)]
            if not to_visit:
                raise ValueError("Circular dependency detected or no progress can be made.")
            logger.debug(f"Visiting {len(to_visit)} files: {[str(p) for p in to_visit]}")
            topo_sorted_files.extend(to_visit)
            visited.update(p.name for p in to_visit)
        topo_sorted_files.reverse()  # Process leaves first
        logger.info(f"Topological sort order: {topo_sorted_files[0:3]}{'...' if len(topo_sorted_files) > 3 else topo_sorted_files}")

        # Now, for each file, find the latest file in the order that has to be processed before it
        # This helps with parallelism
        file_to_latest_dep: dict[Path, Optional[Path]] = {}
        file_index = {p: i for i, p in enumerate(topo_sorted_files)}
        for i, file in enumerate(topo_sorted_files):
            deps = dependency_tree.get(file, [])
            latest_dep = None
            latest_index = -1
            for dep in deps:
                dep_path = Path(dep)
                if dep_path in file_index and file_index[dep_path] < i and file_index[dep_path] > latest_index:
                    latest_dep = dep_path
                    latest_index = file_index[dep_path]
            file_to_latest_dep[file] = latest_dep

        # Sanity check: all latest dep should appear before the file itself
        for i, file in enumerate(topo_sorted_files):
            latest_dep = file_to_latest_dep[file]
            if latest_dep is not None and file_index[latest_dep] >= i:
                raise ValueError(f"Latest dependency {latest_dep} for file {file} appears after the file itself in the processing order (cycle detected?)")

        return [(file, file_to_latest_dep[file]) for file in topo_sorted_files]




@dataclass
class LangFromConfig:
    """Configuration for the source language analysis."""

    enabled: bool = True
    """Whether to enable this source language analysis (useful for automated CLI)."""

    def to_lang_from(self) -> LangFrom:
        raise NotImplementedError
