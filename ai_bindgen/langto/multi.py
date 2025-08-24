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

    def check_code_valid_and_get_next_step(
        self, generated_code: str
    ) -> Optional[LangToGenStep]:
        """Check if the generated code for the step is correct and decide which step to go to next. If the answer is None, the generation is completed successfully."""
        next_step = self.step.check_code_valid_and_get_next_step(generated_code)
        if next_step is not None:
            return LangToMultipleGenStep(
                [self.step] + self.pending_first_steps[1:]
            )
        else:  # Success! Move to next LangToGenStep if any
            remaining_steps = self.pending_first_steps[1:]  # At least one step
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
