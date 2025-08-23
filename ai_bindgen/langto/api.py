import shlex
from ai_bindgen.langfrom.multi import LangFromMultiple
from dataclasses import dataclass
from pathlib import Path
from typing_extensions import List

from mininterface.facet import Optional
from openai.types.chat import ChatCompletionMessageParam

from ai_bindgen.langfrom.api import LangFrom
import subprocess
import shutil


class LangToGenStep:
    """A single step in the binding generation process."""

    @property
    def name(self) -> str:
        """Name of the step."""
        raise NotImplementedError

    def get_instructions(self) -> List[ChatCompletionMessageParam]:
        """Return instructions for the given step.

        These will be the complete context sent to the AI, so it should include all relevant information from previous steps, generated code with feedback, etc.
        """
        raise NotImplementedError

    def is_code_valid(self, generated_code: str) -> bool:
        """Check if the generated code for the step is correct.

        If it is correct, the required output file is written and True is returned.
        Otherwise, False is returned. get_instructions() will be called again (if enough retries remain) to get new instructions.
        """
        raise NotImplementedError

    def next_step(self) -> Optional["LangToGenStep"]:
        """Return the next generation step for the given API file."""
        raise NotImplementedError


class LangTo:
    """Main class that asks AI to generate bindings for a target language."""

    def _supports_from(self, lang_from: LangFrom) -> bool:
        raise NotImplementedError

    def supports_from(self, lang_from: LangFrom) -> bool:
        """Return whether this target language generation supports the given source language analysis."""
        if isinstance(lang_from, LangFromMultiple):
            return all(
                self._supports_from(sub_lang) for sub_lang in lang_from.langs
            )
        return self._supports_from(lang_from)

    def first_step(self, api_file: Path) -> Optional[LangToGenStep]:
        """Return the first generation step for the given API file."""
        raise NotImplementedError


@dataclass
class LangToConfig:
    """Configuration for the target language generation."""

    enabled: bool = True
    """Whether to enable this target language generation (useful for automated CLI)."""

    output_dir: Path = Path("generated_bindings")
    """Output directory for generated bindings."""

    build_cmd: Optional[str] = None
    """Command to build the generated bindings (will be run on each step to provide more diagnostics on error)."""

    def to_lang_to(self) -> LangTo:
        raise NotImplementedError

    def build_diagnostic(self) -> Optional[str]:
        """Return build diagnostics command if set."""
        if not self.build_cmd:
            return None
        build_logs = ""
        p = subprocess.Popen(
            shlex.split(self.build_cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if not p.stdout:
            raise ValueError("Failed to capture build command output.")
        for line in iter(p.stdout.readline, b""):
            print(">>> " + line.rstrip("\r\n"))
            build_logs += line
            if p.poll() is not None:
                break
        retcode = p.wait()
        if retcode != 0:
            return f"Build command failed with exit code {retcode}. Here are the full logs:\n{build_logs}"
        return None

    def ask_delete_old_files_and_create_output_dir(self):
        """Ask the user whether to delete old generated files in the output directory."""
        if self.output_dir.exists():
            while True:
                answer = (
                    input(
                        f"Output directory '{self.output_dir}' already exists. Do you want to delete all old generated files in it? [y/n]: "
                    )
                    .strip()
                    .lower()
                )
                if answer in ("y", "yes"):
                    shutil.rmtree(self.output_dir)
                    break
                elif answer in ("n", "no"):
                    break
                else:
                    print("Please answer 'y' or 'n'.")

        self.output_dir.mkdir(parents=True, exist_ok=True)
