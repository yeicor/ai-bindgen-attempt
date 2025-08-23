from src.ai_bindgen.langfrom.multi import LangFromMultiple
from dataclasses import dataclass
from pathlib import Path
from typing_extensions import List

from mininterface.facet import Optional
from openai.types.chat import ChatCompletionMessageParam

from ai_bindgen.langfrom.api import LangFrom


class LangToGenStep:
    """A single step in the binding generation process."""

    @property
    def name(self) -> str:
        """Name of the step."""
        raise NotImplementedError

    def get_instructions(self) -> List[ChatCompletionMessageParam]:
        """Return instructions for the given step.

        These will be the complete context sent to the AI, so it should include all relevant information from previous steps, generated code with feedback, etc."""
        raise NotImplementedError

    def is_code_valid(self, generated_code: str) -> bool:
        """Check if the generated code for the step is correct.

        If it is correct, the required output file is written and True is returned.
        Otherwise, False is returned. get_instructions() will be called again (if enough retries remain) to get new instructions."""
        raise NotImplementedError

    def next_step(self) -> Optional['LangToGenStep']:
        """Return the next generation step for the given API file."""
        raise NotImplementedError


class LangTo:
    """Main class that asks AI to generate bindings for a target language."""

    def _supports_from(self, lang_from: LangFrom) -> bool:
        raise NotImplementedError

    def supports_from(self, lang_from: LangFrom) -> bool:
        """Return whether this target language generation supports the given source language analysis."""
        if isinstance(lang_from, LangFromMultiple):
            return all(self._supports_from(sub_lang) for sub_lang in lang_from.langs)
        return self._supports_from(lang_from)

    def first_step(self, api_file: Path) -> Optional[LangToGenStep]:
        """Return the first generation step for the given API file."""
        raise NotImplementedError


@dataclass
class LangToConfig:
    """Configuration for the target language generation."""

    enabled: bool = True
    """Whether to enable this target language generation (useful for automated CLI)."""

    output_dir: Path = Path("bindings_out")
    """Output directory for generated bindings."""

    def to_lang_to(self) -> LangTo:
        raise NotImplementedError
