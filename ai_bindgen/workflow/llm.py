from dataclasses import dataclass, field
from functools import cached_property
from typing import Annotated, Any, Callable

from langchain.chat_models import init_chat_model
from langchain_core.messages import AnyMessage
from langgraph.graph import add_messages  # pyright: ignore[reportMissingTypeStubs]
from langmem.short_term import SummarizationNode, RunningSummary  # pyright: ignore[reportMissingTypeStubs]


@dataclass
class LLMConfig:
    """Configuration for the LLMs used in the workflow."""

    model_name: str = "openai:gpt-4.1"
    """Name of the chat model to use."""

    base_url: str = "http://localhost:4141/v1"
    """Base URL for the API endpoint."""

    max_total_tokens: int = 128000
    """Maximum total tokens for the model."""

    max_summary_tokens: int = 16000
    """Maximum tokens for summaries."""

    max_tokens_before_summary: int = 100000
    """Maximum tokens before triggering a summary."""

    @cached_property
    def model(self):
        """Returns the ready to use chat model."""
        return init_chat_model(self.model_name)

    @cached_property
    def summarization_node(self):
        """Creates and returns a SummarizationNode with the configured parameters."""
        return SummarizationNode(
            model=self.model.bind(max_tokens=self.max_summary_tokens),
            max_tokens=self.max_total_tokens,
            max_tokens_before_summary=self.max_tokens_before_summary,
            max_summary_tokens=self.max_summary_tokens,
        )


replace: Callable[[Any, Any], Any] = lambda old, new: new  # pyright: ignore[reportExplicitAny, reportAny]


@dataclass
class LLMState:
    """Global LLM state for the binding generation workflow."""

    messages: Annotated[list[AnyMessage], add_messages] = field(default_factory=list)
    """Latest messages exchanged with the LLM."""

    context: Annotated[dict[str, RunningSummary], replace] = field(default_factory=dict)
    """Context expected by the SummarizationNode to keep track of running summaries."""
