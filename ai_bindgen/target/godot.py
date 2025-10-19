from typing import override

from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from ai_bindgen.origin.api_result import OriginAnalysis
from ai_bindgen.target.api import TargetConfig
from ai_bindgen.workflow.context import Context
from ai_bindgen.workflow.state import State


class GodotTargetConfig(TargetConfig):
    """Configuration for generating Godot bindings."""

    @override
    def workflow_for(self, origin: OriginAnalysis, ref: str) -> StateGraph[State, Context, State, State]:
        graph = StateGraph(State, context_schema=Context)

        def node_action(state: State) -> State:
            return state

        _ = graph.add_node("main", node_action)  # pyright: ignore[reportUnknownMemberType]
        _ = graph.add_edge(START, "main")
        _ = graph.add_edge("main", END)

        return graph

    @override
    def workflow_check_for(self, origin: OriginAnalysis, refs: list[str]) -> StateGraph[State, Context, State, State]:
        graph = StateGraph(State, context_schema=Context)

        def node_action(state: State) -> State:
            return state

        _ = graph.add_node("main", node_action)  # pyright: ignore[reportUnknownMemberType]
        _ = graph.add_edge(START, "main")
        _ = graph.add_edge("main", END)

        return graph
