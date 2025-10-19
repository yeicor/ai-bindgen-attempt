from functools import cached_property
from collections.abc import Generator
from pathlib import Path
import pickle
from dataclasses import dataclass
from typing import override

@dataclass(frozen=True)
class CodeChunk:
    """Represents a chunk of code for binding generation."""

    id: str
    """String identifier (e.g., <file_name> or <file_name+function_name>)"""

    @property
    def content(self) -> str:
        """The code content for this chunk"""
        raise NotImplementedError()


@dataclass(frozen=True)
class CodeChunkFile(CodeChunk):
    """A CodeChunk sourced from a file."""

    _path: Path
    """Path to the file containing the code chunk."""

    @property
    @override
    def content(self) -> str:
        return self._path.read_text(encoding="utf-8")


@dataclass(frozen=True)
class Dependency:
    """Represents a dependency between code chunks."""

    id: str
    """String identifier (e.g., <file_name> or <file_name+function_name>)"""

    chunks: frozenset[CodeChunk]
    """Set of code chunks that this dependency finds relevant for context."""


@dataclass
class OriginAnalysis:
    """Result of the analysis of the source language codebase."""

    dependencies: dict[Dependency, frozenset[Dependency]]
    """Mapping of node to its dependencies.

    Usually, the contents are paths. However, they can be other references like function names
    (must be supported by the target language). The dependency graph must have no cycles."""

    def save(self, path: str) -> None:
        with open(path, "wb") as f:
            pickle.dump(self, f)


    @staticmethod
    def load(path: str) -> "OriginAnalysis":
        with open(path, "rb") as f:
            return pickle.load(f)  # pyright: ignore[reportAny]

    @cached_property
    def rev_dependencies(self) -> dict[Dependency, frozenset[Dependency]]:
        """
        Returns a mapping from each node to the set of nodes that depend on it.
        Cached after first computation.
        """
        rev_deps: dict[Dependency, set[Dependency]] = {node: set() for node in self.dependencies}
        for node, deps in self.dependencies.items():
            for dep in deps:
                rev_deps[dep].add(node)
        # Convert sets to frozensets for consistency
        return {node: frozenset(deps) for node, deps in rev_deps.items()}

    def yield_bottom_up_dependencies(self) -> Generator[Dependency, None, None]:
        """
        Yields each element of dependencies in bottom-up order (breadth-first-like),
        starting with those with empty frozenset of dependencies and ending with roots.
        Supports disconnected nodes.
        Uses reverse dependencies for efficient traversal.
        """
        # Use reverse dependencies to traverse bottom-up without explicit counts
        visited: set[Dependency] = set()
        # Start with nodes that have no dependencies
        queue = [node for node, deps in self.dependencies.items() if not deps]

        while queue:
            node = queue.pop()
            if node in visited:
                continue
            yield node
            visited.add(node)
            # For each node that depends on this node, check if all its dependencies are visited
            for dependent in self.rev_dependencies.get(node, frozenset()):
                if dependent not in visited:
                    if all(dep in visited for dep in self.dependencies[dependent]):
                        queue.append(dependent)

        if len(visited) < len(self.dependencies):
            # Short cycle report
            unvisited = set(self.dependencies) - visited
            cycle_nodes = ', '.join(str(node.id) for node in unvisited)
            raise ValueError(f"Cycle detected in dependencies! Nodes involved: {cycle_nodes}")
