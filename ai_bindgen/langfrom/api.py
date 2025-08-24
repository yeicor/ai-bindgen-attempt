from dataclasses import dataclass
from pathlib import Path

import threading
from typing import Callable, Optional, Tuple, List, Iterator, Set, Dict
import logging

logger = logging.getLogger(__name__)


class DependencyForest:
    """
    Represents a forest of dependency trees for API files.
    Supports bottom-up exploration as trees are generated.
    Thread-safe writer-reader interaction: elements can be added after __init__,
    generator waits for new elements while not marked as complete.
    """

    dependency_map: Dict[Path, Set[Path]]
    """Map of file to its dependencies."""
    length_hint: Optional[int] = None
    """Expected number of files to process, if known. It does not need to be exact and can be updated over time."""
    _lock: threading.RLock
    _condition: threading.Condition
    _completed: bool

    def __init__(self, dependency_map: Dict[Path, Set[Path]] = {}):
        self.dependency_map = dependency_map
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._completed = False

    def add(self, file: Path, dependencies: Set[Path]):
        """
        Thread-safe method to add a new file and its dependencies.
        Notifies waiting generator.
        All dependencies must be known when calling this (not recursively).
        """
        with self._condition:
            assert file not in self.dependency_map, (
                str(file) + " already in dependency map"
            )
            self.dependency_map[file] = dependencies
            if self.length_hint and len(self.dependency_map) > self.length_hint:
                self.length_hint = len(self.dependency_map)
            self._condition.notify_all()

    def mark_completed(self):
        """
        Mark the forest as completed. Generator will exit when all elements are processed.
        """
        with self._condition:
            self._completed = True
            self._condition.notify_all()

    def bottom_up_generator(self) -> Iterator[Tuple[Path, Optional[Path]]]:
        """
        Yields (file, latest_dep) in bottom-up order as soon as they are available.
        Waits for new elements if not marked as completed.
        latest_dep is the latest dependency (already processed) for the file.
        Thread-safe: waits for new files/dependencies if not completed.
        """
        processed: Set[Path] = set()
        file_to_latest_dep: Dict[Path, Optional[Path]] = {}
        processed_order: List[Path] = []

        # We need to keep a local copy of remaining_deps that updates as new files/deps are added
        with self._lock:
            remaining_deps = {k: set(v) for k, v in self.dependency_map.items()}

        while True:
            with self._condition:
                # Update remaining_deps with any new files/deps
                for k in self.dependency_map:
                    if k not in remaining_deps:
                        remaining_deps[k] = set(self.dependency_map[k])

                # Find all files whose dependencies are all processed
                ready = [k for k, v in remaining_deps.items() if v <= processed]
                if self._completed and len(remaining_deps) == 0:
                    break
                if not ready:
                    if self._completed:
                        ready = [self._break_cycle(remaining_deps)]
                    else:
                        # Wait for new elements to be added or completion
                        self._condition.wait()
                        continue

            # Yield outside the condition to let the analysis continue
            for file in ready:
                # Find latest dependency among already processed files
                deps = self.dependency_map.get(file, set())
                latest_dep = None
                latest_index = -1
                for dep in deps:
                    if dep in processed:
                        idx = processed_order.index(dep)
                        if idx > latest_index:
                            latest_index = idx
                            latest_dep = dep
                file_to_latest_dep[file] = latest_dep
                processed.add(file)
                processed_order.append(file)
                yield (file, latest_dep)
                del remaining_deps[file]

    def _break_cycle(self, remaining_deps) -> Path:
        # If completed but still have unready files, break cycles arbitrarily
        cycle_start = next(iter(remaining_deps))
        # Try to detect a cycle for logging
        cycle = [cycle_start]
        visited = set(cycle)
        while True:
            deps = remaining_deps.get(cycle[-1], set())
            if not deps:
                break
            next_dep = next(iter(deps))
            if next_dep in visited:
                cycle_start_index = cycle.index(next_dep)
                cycle.append(next_dep)
                cycle = cycle[cycle_start_index:]
                break
            cycle.append(next_dep)
            visited.add(next_dep)
        logger.warning(
            f"Cyclic dependency detected in files: {' -> '.join(str(p) for p in cycle)}. Breaking the cycle arbitrarily. This may cause step-by-step validation issues in generated code."
        )
        return cycle[0]


class LangFrom:
    """Main class that analyzes source code to extract API information."""

    def find_dependency_trees(self, dependency_forest: DependencyForest):
        """Find dependencies between API files building a forest structure. Can be called in a background thread to populate the forest while processing starts."""
        raise NotImplementedError

    def file_processing_order(
        self,
    ) -> Tuple[
        Iterator[Tuple[Path, Optional[Path]]], Callable[[], Optional[int]]
    ]:
        """
        Returns a generator yielding (file, latest_dep) in the order they should be processed.
        If a result is already available, yields it instantly.
        """
        logger.info("Analyzing dependency tree... (in the background)")
        dependency_forest = DependencyForest()
        threading.Thread(
            target=self.find_dependency_trees,
            args=(dependency_forest,),
            daemon=True,
        ).start()
        return (
            dependency_forest.bottom_up_generator(),
            lambda: dependency_forest.length_hint,
        )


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
