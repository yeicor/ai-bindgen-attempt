from openai.types.chat import ChatCompletionMessageParam
from typing_extensions import List
from mininterface import Path, dataclass
from mininterface.tag.path_tag import Optional
from ai_bindgen.langto.api import LangTo, LangToGenStep


class LangToMultipleGenStep(LangToGenStep):
    """A generation step that combines multiple LangToGenStep instances."""

    pending_first_steps: List[
        LangToGenStep
    ]  # Not really first steps, only initially

    def __init__(self, pending_first_steps: List[LangToGenStep]):
        assert pending_first_steps, "At least one step is required"
        self.pending_first_steps = pending_first_steps

    @property
    def step(self) -> LangToGenStep:
        return self.pending_first_steps[0]

    @property
    def name(self) -> str:
        """Name of the step."""
        return self.step.name

    def get_instructions(self) -> List[ChatCompletionMessageParam]:
        """Return instructions for the given step."""
        return self.step.get_instructions()

    def is_code_valid(self, generated_code: str) -> bool:
        """Check if the generated code for all steps is correct."""
        return self.step.is_code_valid(generated_code)

    def next_step(self) -> Optional["LangToGenStep"]:
        """Return the next generation step for the given API file."""
        next_step = self.step.next_step()
        if next_step is not None:
            return LangToMultipleGenStep(
                [self.step] + self.pending_first_steps[1:]
            )
        else:
            remaining_steps = self.pending_first_steps[
                1:
            ]  # Always at least one step if present
            if not remaining_steps:
                return None
            return LangToMultipleGenStep(remaining_steps)


@dataclass
class LangToMultiple(LangTo):
    """Class that combines multiple LangTo instances."""

    lang_tos: List[LangTo]
    """List of LangTo instances to combine."""

    def __init__(self, lang_tos: List[LangTo]):
        self.lang_tos = lang_tos

    def first_step(self, api_file: Path) -> Optional[LangToGenStep]:
        """Return the first generation step for the given API file."""
        all_first_steps = [l.first_step(api_file) for l in self.lang_tos]
        all_first_steps = [s for s in all_first_steps if s is not None]
        if not all_first_steps:
            return None
        return LangToMultipleGenStep(all_first_steps)
