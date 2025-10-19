from typing import Any
from collections.abc import AsyncIterator
import os
from langchain_community.docstore.document import Document
from langgraph.graph.state import CompiledStateGraph, RunnableConfig, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from pydantic import BaseModel
from tqdm.auto import tqdm
from ai_bindgen.build.api import BuildConfig
from ai_bindgen.origin.api_result import Dependency, OriginAnalysis
from ai_bindgen.workflow.context import Context
from ai_bindgen.workflow.state import State
import logging
from ai_bindgen.workflow.tools.memory import LongTermMemory
from langgraph.graph import END, START  # pyright: ignore[reportMissingTypeStubs]


logger = logging.getLogger(__name__)
logger = logging.getLogger(__name__)


class TargetConfig(BaseModel):
    """Configuration for the target language code generation."""

    output_dir: str = "generated_bindings"
    """Directory to output the generated code."""

    check_every: int = 80
    """Number of dependencies to process before taking a checkpoint."""

    def workflow_for(self, origin: OriginAnalysis, dep: Dependency) -> StateGraph[State, Context, State, State]:
        """Given an origin analysis and a reference (e.g., a file path or function name), builds a workflow
        that generates bindings for that reference."""
        _ = origin, dep  # Unused for now
        raise NotImplementedError()

    def workflow_check_for(self, origin: OriginAnalysis, deps: list[Dependency]) -> StateGraph[State, Context, State, State]:
        """Given an origin analysis and a list of references processed since the last checkpoint,
        builds a workflow that checks the generated bindings up to this point and edits them if necessary."""
        _ = origin, deps  # Unused for now
        raise NotImplementedError()

    def _full_workflow(self,analysis: OriginAnalysis) -> CompiledStateGraph[State, Context, State, State]:
        """Builds a workflow that generates bindings for the given origin analysis and target language."""

        logger.info("Building binding generation workflow for %d dependencies...", len(analysis.dependencies))
        graph = StateGraph(state_schema=State, context_schema=Context)

        # Set up checkpointing
        recent_deps: list[Dependency] = []
        last_check: str | None = None
        checkpoint_id: int = 0

        def do_checkpoint(checkpoint_id: str, recent_deps: list[Dependency], last_checkpoint_id: str | None):
            # Define the checkpoint node as a subgraph
            check_subgraph = self.workflow_check_for(analysis, recent_deps)
            _ = graph.add_node(checkpoint_id, check_subgraph.compile())  # pyright: ignore[reportUnknownMemberType]
            _ = graph.add_edge([dep.id for dep in recent_deps], checkpoint_id)
            if last_checkpoint_id is not None:  # Link from last checkpoint to recent refs
                for dep in recent_deps:
                    _ = graph.add_edge(last_checkpoint_id, dep.id)

        # Add nodes for each dependency in bottom-up order
        for dep in analysis.yield_bottom_up_dependencies():
            # Define the node as a subgraph
            subgraph = self.workflow_for(analysis, dep)
            _ = graph.add_node(dep.id, subgraph.compile())  # pyright: ignore[reportUnknownMemberType]

            # Links to this node
            linked_from = list(d.id for d in analysis.dependencies[dep]) or START
            _ = graph.add_edge(linked_from, dep.id)

            # Detect end links
            if not analysis.rev_dependencies[dep]:
                _ = graph.add_edge(dep.id, END)

            # Checkpointing
            recent_deps.append(dep)
            if len(recent_deps) >= self.check_every:
                checkpoint_ref = f"check_{checkpoint_id}"
                checkpoint_id += 1
                do_checkpoint(checkpoint_ref, recent_deps, last_check)
                last_check = checkpoint_ref
                recent_deps = []

        if recent_deps:
            checkpoint_ref = f"check_{checkpoint_id}"
            checkpoint_id += 1
            do_checkpoint(checkpoint_ref, recent_deps, last_check)

        logger.info("Compiling binding generation workflow with %d states...", len(graph.nodes))
        return graph.compile()  # pyright: ignore[reportUnknownMemberType]


    async def generate(self, analysis: OriginAnalysis, _build: BuildConfig) -> None:
        ltmemory_sources = LongTermMemory()
        ltmemory_dir = os.path.join(self.output_dir, ".long-term-memory")
        if os.path.exists(ltmemory_dir):
            logger.warning("Loading existing long-term memory from %s...", ltmemory_dir)
            ltmemory_sources.load(ltmemory_dir)
        else:
            logger.info("Preparing long term memory of origin sources...")
            os.makedirs(ltmemory_dir, exist_ok=True)
            for dep in tqdm(analysis.dependencies, desc="Processing dependencies"):
                ltmemory_sources.add_documents([Document(chunk.content, id=chunk.id) for chunk in dep.chunks])
            ltmemory_sources.save(ltmemory_dir)

        logger.info("Building binding generation workflow...")
        graph = self._full_workflow(analysis)

        logger.info("Starting to execute workflow...")
        input_state = State()
        runtime_config: RunnableConfig = {"recursion_limit": 5 * len(graph.nodes)}
        context = Context(self)
        stream: AsyncIterator[dict[str, Any] | Any]  # pyright: ignore[reportExplicitAny]
        stream = graph.astream(  # pyright: ignore[reportUnknownMemberType]
            input_state, runtime_config, context=context, subgraphs=True
        )
        async for step in stream:
            logger.info("Step: %s", step)
