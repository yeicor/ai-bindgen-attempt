from dataclasses import dataclass

from ai_bindgen.workflow.llm import LLMState


@dataclass
class State(LLMState):
    """Global state for the binding generation workflow."""
