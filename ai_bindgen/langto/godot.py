from functools import cached_property
import logging
from pathlib import Path
from dataclasses import dataclass, field
from enum import Enum
from jinja2.runtime import StrictUndefined
from openai.types.chat import ChatCompletionMessageParam
from typing_extensions import List, Optional
from ai_bindgen.langfrom.api import LangFrom
from ai_bindgen.langfrom.cpp import LangFromCpp
from ai_bindgen.langto.api import (
    HandleOldFilesOption,
    LangTo,
    LangToConfig,
    LangToGenStep,
)
from jinja2 import Template

from ai_bindgen.utils import grab_url_contents_cached

logger = logging.getLogger(__name__)


class GodotGenStep(Enum):
    HEADER = 0
    IMPLEMENTATION = 1
    XML_DOC = 2
    REGISTER_TYPES = 3


GO_BACK_STEP_CMD = "<GO_BACK>"  # Allows the AI to go back to a previous step if it realizes something was wrong
GO_BACK_RESTART_MAX_ATTEMPTS = 6  # Max number of times the AI can retry the current step before forcing a restart with full context


class LangToGodot(LangTo):
    """Main class that asks AI to generate Godot bindings."""

    cfg: "LangToGodotConfig"
    """Configuration for Godot generation."""

    example_h: str
    example_cpp: str
    example_doc: str
    example_types_cpp: str

    def __init__(self, cfg: "LangToGodotConfig"):
        self.cfg = cfg
        self.example_h = grab_url_contents_cached(
            "https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/src/example.h"
        )
        self.example_cpp = grab_url_contents_cached(
            "https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/src/example.cpp"
        )
        self.example_doc = grab_url_contents_cached(
            "https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/doc_classes/Example.xml"
        )
        self.example_types_cpp = grab_url_contents_cached(
            "https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/src/register_types.cpp"
        )
        self.cfg.handle_old_files()

    def _supports_from(self, lang_from: LangFrom) -> bool:
        if isinstance(lang_from, LangFromCpp):
            return True
        return False

    def first_step(self, api_file: Path) -> Optional[LangToGenStep]:
        step: Optional[LangToGodotGenStep] = LangToGodotGenStep(
            self, api_file, GodotGenStep.HEADER, []
        )
        # Add the initial step template to the chat history
        step.chat_history.append(
            {
                "role": "system",
                "content": _initial_step_template.render(
                    context={
                        "header": {
                            "name": api_file.name,
                            "content": api_file.read_text(),
                        }
                    }
                ),
            }
        )
        # In keep mode, only skip steps whose output files already exist (ALL OF THEM, REMOVE THEM OTHERWISE due to chat history)
        if self.cfg.old_files == HandleOldFilesOption.keep:
            missing = False
            for gen_step in GodotGenStep:
                if not step.output_path_for_step(gen_step).exists():
                    missing = True
                    break
            if not missing:
                logger.info(
                    f"All output files for {api_file} already exist, skipping generation."
                )
                return None
        return step


@dataclass
class FileGenerationConfig:
    """Configuration for each file type to generate."""

    file_name: str
    example_code: str
    lang: str
    rules: List[str]
    description: str


class LangToGodotGenStep(LangToGenStep):
    """A single step in the Godot binding generation process."""

    lang: LangToGodot
    """Reference to the parent LangToGodot instance."""

    header_path: Path
    """Path to the original C++ header file."""

    step: GodotGenStep
    """Current step enum (HEADER, IMPLEMENTATION, XML_DOC, REGISTER_TYPES)."""

    diagnostics: List[str] = []
    """Diagnostics from the last code validation attempt (set after is_code_valid())."""

    chat_history: List[ChatCompletionMessageParam]
    """Chat history of previous messages (including instructions and generated code) to provide context to the AI."""

    changed_task: bool = True
    """Whether the task has changed and needs re-introducing (new step or going back)."""

    num_attempts: int = 0
    """Number of retries attempted for this step (to force restarts with context if needed)."""

    def __init__(
        self,
        lang: LangToGodot,
        header_path: Path,
        step: GodotGenStep,
        chat_history: List[ChatCompletionMessageParam],
        changed_task: bool = True,
        num_attempts: int = 0,
    ):
        self.lang = lang
        self.header_path = header_path
        self.step = step
        self.diagnostics = []
        self.chat_history = chat_history or []
        self.changed_task = changed_task
        self.num_attempts = num_attempts

    @property
    def name(self) -> str:
        return "Generate " + self.output_path.name

    @cached_property
    def output_path(self) -> Path:
        return self.output_path_for_step(self.step)

    def output_path_for_step(self, step: GodotGenStep) -> Path:
        if step == GodotGenStep.HEADER:
            return self.lang.cfg.output_dir / (
                self.lang.cfg.prefix + self.header_path.stem + ".hxx"
            )
        elif step == GodotGenStep.IMPLEMENTATION:
            return self.lang.cfg.output_dir / (
                self.lang.cfg.prefix + self.header_path.stem + ".cpp"
            )
        elif step == GodotGenStep.XML_DOC:
            return self.lang.cfg.output_dir / (
                self.lang.cfg.prefix + self.header_path.stem + ".xml"
            )
        elif step == GodotGenStep.REGISTER_TYPES:
            return self.lang.cfg.output_dir / (
                self.lang.cfg.prefix + "register_types.cpp"
            )
        raise ValueError(f"Unknown step: {step}")

    @cached_property
    def file_gen_config(self) -> FileGenerationConfig:
        if self.step == GodotGenStep.HEADER:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_h,
                lang="cpp",
                description="binding header file",
                rules=[
                    "Create binding classes inheriting from RefCounted, using the prefix from config for class names.",
                    f'Include the original header file "{self.header_path.name}" and necessary Godot includes (e.g. godot_cpp/classes/*, godot_cpp/core/class_db.hpp).',
                    "Declare binding methods for all public methods from original classes, converting C++ types to Godot equivalents (e.g. std::string -> String, use String instead of String &).",
                    "Do not generate methods for templates.",
                    "Add _bind_methods() declaration.",
                    "Do not define method implementations in the header; only declarations. Implementations go in the .cpp file.",
                    "Wrap wrapper classes with the same preprocessor directives found in the original header, but do not include the original header's include guard. Only use preprocessor directives for platform-specific or similar conditions.",
                    "Protect the generated header file with a custom ifndef guard. Do not add extra guards to includes or wrap the binding with ifdef of the header file.",
                    "Always link enums to a class; create a dummy class if needed.",
                    f'All generated types should have the "{self.lang.cfg.prefix}" prefix exactly to avoid name clashes.',
                    "godot_cpp/variant/float.hpp and godot_cpp/variant/int.hpp do not exist and are not needed to work with those."
                    "Avoid generating enums for macros like TRUE_ and FALSE_, unless they are clearly intended to be enums."
                    "Convert constructors to methods named new, and implement the destructor. Constructors are not static but are bound statically within Godot.",
                    "Use a private pointer to the original C++ object.",
                    "Only variants or other wrapped objects can be passed through the generated interface."
                    "Do not create a wrapper for classes that have no callable methods from Godot other than the constructor.",
                    "If you publish an enum and a method uses it, use the enum type directly instead of int.",
                    "Follow Godot conventions: snake_case for methods, PascalCase for classes. Keep the API as close as possible to the original.",
                    "Preserve documentation from the original header unless additional notes are needed for the bindings.",
                    # SPECIFIC TO OPENCASCADE (For testing, should be moved to user-defined rules)
                    "Only write wrappers for types marked with Standard_EXPORT or similar macros.",
                ]
                + self.lang.cfg.rules_h,
            )
        elif self.step == GodotGenStep.IMPLEMENTATION:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_cpp,
                lang="cpp",
                description="binding implementation file",
                rules=[
                    "Include the binding header file.",
                    "Implement all declared methods by converting types and delegating calls to the original C++ object. Only perform minimal conversions as needed.",
                    "Implement _bind_methods() to register all public methods, always casting method types to avoid overload resolution errors.",
                    "Catch all exceptions and convert them to safe, helpful errors using ERR_PRINT_ED(m_msg) and related macros (ERR_FAIL_NULL_V_MSG, ERR_FAIL_COND_V_MSG, etc.) where appropriate.",
                    "Use VariantInternal::get_byte_array instead of get_packed_byte_array.",
                    "Protect wrapper classes with the same preprocessor directives as in the original header.",
                    # SPECIFIC TO OPENCASCADE (For testing, should be moved to user-defined rules)
                    "For OpenCASCADE: use Standard_Failure from Standard_Failure.hxx for exception hierarchy.",
                ]
                + self.lang.cfg.rules_cpp,
            )
        elif self.step == GodotGenStep.XML_DOC:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_doc,
                lang="xml",
                description="documentation file",
                rules=[
                    "Follow the structure and tags from the Godot example documentation (e.g. <class>, <method>, <property>).",
                    "Document all classes and methods from the binding header, including parameters and return values.",
                    "Ensure the XML is well-formed and valid according to Godot's documentation requirements.",
                    "Base documentation on the original header, adding relevant notes or warnings for the binding as needed.",
                ]
                + self.lang.cfg.rules_xml,
            )
        elif self.step == GodotGenStep.REGISTER_TYPES:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_types_cpp,
                lang="cpp",
                description="register types file",
                rules=[
                    f"Include the newly created binding header file {self.output_path_for_step(GodotGenStep.HEADER).name}.",
                    "Add all binding classes using the correct Godot macros.",
                    "Only add lines for new bindings; do not remove or modify unrelated headers or classes.",
                ],
            )
        raise ValueError(f"Unknown step: {self.step}")

    def get_instructions(self) -> List[ChatCompletionMessageParam]:
        template_vars = {"config": self, "GO_BACK_STEP_CMD": GO_BACK_STEP_CMD}
        raw_prompt = ""
        if self.changed_task:
            raw_prompt = _task_only_common_step_template.render(**template_vars)
        raw_prompt += _diagnostics_only_common_step_template.render(
            **template_vars
        )
        # Append the new user message for this step to the chat history
        self.chat_history.append({"role": "user", "content": raw_prompt})
        while True:  # Check the token count and trim history if needed
            max_tokens = 100000
            total_tokens = 0
            for msg in self.chat_history:
                text = msg.get("content", "")
                assert (
                    isinstance(text, str) and text != ""
                ), "Message content must be a non-empty string"
                total_tokens += len(text) // 4 + 4  # Rough estimate
            if total_tokens > max_tokens:
                logger.warning(
                    f"Chat history for {self.output_path} exceeds {max_tokens} tokens, trimming oldest messages."
                )
                self.chat_history.pop(0)
            else:
                break
        return self.chat_history

    _already_generated_register_types = False

    def check_code_valid_and_get_next_step(
        self, generated_code: str
    ) -> Optional[LangToGenStep]:
        # Check if this is the first time and generate register_types.hxx/cpp if needed
        _register_types_cpp_path = self.output_path_for_step(
            GodotGenStep.REGISTER_TYPES
        )
        if (
            self.step == GodotGenStep.HEADER
            and not _register_types_cpp_path.exists()
        ):
            _register_types_cpp_path.write_text(
                _register_types_cpp_template.render(config=self.__dict__)
            )
            _register_types_h_path = _register_types_cpp_path.with_suffix(
                ".hxx"
            )
            _register_types_h_path.write_text(
                _register_types_h_template.render(config=self.__dict__)
            )
            logger.info(
                f"Generated empty {_register_types_cpp_path} and {_register_types_h_path} as they did not exist."
            )
            assert (
                not self._already_generated_register_types
            ), "Should only generate once"
            self._already_generated_register_types = True

        # Record the response in the chat history for context
        self.chat_history.append(
            {
                "role": "assistant",
                "content": f"```{self.file_gen_config.lang}\n{generated_code}\n```",
            }
        )

        # Decide what to do next based on the generated code
        if GO_BACK_STEP_CMD in generated_code:
            # Allow the AI to go back to a previous step if it realizes something!
            logger.info(
                f"AI requested to go back a step from {self.step.name} for {self.output_path}."
            )
            delta_step = -1
        elif not self._is_code_valid(generated_code):
            if self.num_attempts + 1 >= GO_BACK_RESTART_MAX_ATTEMPTS:
                # Too many attempts, force a restart with full context
                logger.info(
                    f"Maximum attempts reached for step {self.step.name} for {self.output_path}, forcing a restart with full context."
                )
                self.chat_history.append(
                    {
                        "role": "system",
                        "content": "You have made multiple attempts to fix the code but it is still not valid. Please try again from the first task with the experience learned so far.",
                    }
                )
                # Force a restart with full context
                delta_step = -self.step.value
            else:  # Retry the same step
                delta_step = 0
        else:  # Valid code, go to next step
            delta_step = 1
        return self.delta_step(delta_step, keep_diagnostics=delta_step <= 0)

    def _is_code_valid(self, generated_code: str) -> bool:
        self.diagnostics = []

        if self.step in [
            GodotGenStep.HEADER,
            GodotGenStep.IMPLEMENTATION,
            GodotGenStep.REGISTER_TYPES,
        ]:
            self._validate_cpp_code(generated_code)
        elif self.step == GodotGenStep.XML_DOC:
            self._validate_xml_code(generated_code)

        logger.info(
            "Diagnostics: "
            + "\n".join(
                [str(d).replace("\\n", "\n")[:160] for d in self.diagnostics]
            )
        )

        is_valid = len(self.diagnostics) == 0
        if is_valid:
            self.output_path.write_text(generated_code)
            logger.debug(f"Wrote generated code to {self.output_path}")
        return is_valid

    def _validate_cpp_code(self, generated_code: str):
        if not generated_code.strip():
            self.diagnostics.append("Generated code is empty or not found")

        if self.step == GodotGenStep.HEADER:
            if not any(guard in generated_code for guard in ["#ifndef"]):
                self.diagnostics.append(
                    "Header file missing include guards (use ifndef instead of pragma)"
                )

        if self.step == GodotGenStep.REGISTER_TYPES:
            self._validate_register_types_code(generated_code)

        # Lastly, rebuild the project and report any errors on failure. FIXME: ignore warnings for now?
        if len(self.diagnostics) == 0:  # It is slow, so avoid if possible
            old_code = (
                self.output_path.read_text()
                if self.output_path.exists()
                else None
            )
            self.output_path.write_text(generated_code)
            bd = self.lang.cfg.build_diagnostic()
            if bd:
                self.diagnostics.append(bd)
            if old_code is not None:
                self.output_path.write_text(old_code)
            else:
                self.output_path.unlink()

    def _validate_register_types_code(self, generated_code: str):
        prev_path = self.output_path_for_step(GodotGenStep.REGISTER_TYPES)
        assert prev_path.exists(), "Should exist as we created it if needed"
        prev_code = prev_path.read_text()

        def extract_includes(code):
            return [
                line.strip()
                for line in code.splitlines()
                if line.strip().startswith("#include")
            ]

        def extract_gdregister_lines(code):
            return [
                line.strip()
                for line in code.splitlines()
                if line.strip().startswith("GDREGISTER_")
            ]

        prev_includes = extract_includes(prev_code)
        new_includes = extract_includes(generated_code)

        prev_gdregister = extract_gdregister_lines(prev_code)
        new_gdregister = extract_gdregister_lines(generated_code)

        for incl in prev_includes:
            if incl not in new_includes:
                self.diagnostics.append(
                    f"Header include removed or modified: '{incl}' must remain unchanged."
                )

        for gdcl in prev_gdregister:
            if gdcl not in new_gdregister:
                self.diagnostics.append(
                    f"GDREGISTER macro line removed or modified: '{gdcl}' must remain unchanged."
                )

        expected_hxx = f'#include "{self.lang.cfg.prefix}register_types.hxx"'
        if expected_hxx not in new_includes:
            self.diagnostics.append(
                f"Missing import for new hxx file: '{expected_hxx}' must be included."
            )

        # No .h file imported
        if any(
            line.strip().startswith("#include")
            and (line.strip().endswith('.h"') or line.strip().endswith(".h>"))
            and ("gdextension_interface.h" not in line)
            for line in new_includes
        ):
            self.diagnostics.append(
                "Imports for .h files are not allowed (except for gdextension_interface.h); only import the generated .hxx binding headers."
            )

        # Generic dumb error last
        if len(generated_code) < len(prev_code) // 1.2:
            self.diagnostics.append(
                "Generated code is unexpectedly short, remember to include all previous content and only add new lines for new bindings."
            )

    def _validate_xml_code(self, generated_code: str):
        if not generated_code.strip().startswith(
            "<?xml"
        ) and not generated_code.strip().startswith("<class"):
            self.diagnostics.append(
                "Generated XML does not appear to be valid XML documentation"
            )

    def delta_step(
        self, step_diff: int, keep_diagnostics: bool
    ) -> Optional["LangToGodotGenStep"]:
        next_step_value = self.step.value + step_diff
        if next_step_value == GodotGenStep.REGISTER_TYPES.value + 1:
            return None
        new_step = LangToGodotGenStep(
            self.lang,
            self.header_path,
            GodotGenStep(next_step_value),
            list(self.chat_history),
            step_diff != 0,
            (self.num_attempts + 1) if step_diff == 0 else 0,
        )
        if keep_diagnostics:
            new_step.diagnostics = self.diagnostics
        # Delete files if going back steps
        for s in range(self.step.value, new_step.step.value, -1):
            path_to_delete = self.output_path_for_step(GodotGenStep(s))
            if (
                path_to_delete.exists()
                and GodotGenStep(s) != GodotGenStep.REGISTER_TYPES
            ):
                path_to_delete.unlink()
                logger.info(f"Deleted {path_to_delete} due to going back step")
        logger.debug(
            f"Moving to step {new_step.step.name} with num_attempts={new_step.num_attempts}"
        )
        return new_step


_initial_step_template = Template(
    """You are creating a Godot GDExtension wrapper that provides direct bindings for the original C++ classes.

You are currently working on creating the wrapper for the following C++ header ({{ context.header.name }}):
```cpp
{{ context.header.content }}
```
""",
    undefined=StrictUndefined,
)

_task_only_common_step_template = Template(
    """Your next task is to generate the {{ config.file_gen_config.description }} ({{ config.file_gen_config.file_name }}).

Here is an example of the desired output for an unrelated header file:
```{{ config.file_gen_config.lang }}
{{ config.file_gen_config.example_code }}
```

Your must follow the style of the example while also conforming to these task rules exactly:
{% for req in config.file_gen_config.rules -%}
{{ loop.index }}. {{ req }}
{%- endfor %}
""",
    undefined=StrictUndefined,
)

_diagnostics_only_common_step_template = Template(
    """{% if config.diagnostics -%}
The following issues were found with the generated code:
{% for diagnostic in config.diagnostics -%}
- {{ diagnostic }}
{%- endfor %}
{%- endif %}

Please fix these issues and write the full contents of the valid file.
Generate only the {{ config.file_gen_config.description }} ({{ config.file_gen_config.file_name }}) content wrapped with triple backticks (```{{ config.file_gen_config.lang}}). No need for explanations.
If you realize you made any mistake in a previous step (e.g. generating the header), you can go back one step by including the special command "{{ GO_BACK_STEP_CMD }}" anywhere in the code. This will take you back one step, and you will have to regenerate that file first.
""",
    undefined=StrictUndefined,
)


_register_types_h_template = Template(
    """#ifndef {{ config.lang.cfg.prefix }}REGISTER_TYPES_H
#define {{ config.lang.cfg.prefix }}REGISTER_TYPES_H

#include <godot_cpp/core/class_db.hpp>

using namespace godot;

void initialize_{{ config.lang.cfg.module_name }}_module(ModuleInitializationLevel p_level);
void uninitialize_{{ config.lang.cfg.module_name }}_module(ModuleInitializationLevel p_level);

#endif // {{ config.lang.cfg.prefix }}REGISTER_TYPES_H
""",
    undefined=StrictUndefined,
)

_register_types_cpp_template = Template(
    """#include "{{ config.lang.cfg.prefix }}register_types.hxx"

#include <gdextension_interface.h>

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/core/defs.hpp>
#include <godot_cpp/godot.hpp>

// Example: #include "{{ config.lang.cfg.prefix }}Example.hxx"

using namespace godot;

void initialize_{{ config.lang.cfg.module_name }}_module(ModuleInitializationLevel p_level) {
	if (p_level != MODULE_INITIALIZATION_LEVEL_SCENE) {
		return;
	}

	// Example: GDREGISTER_CLASS({{ config.lang.cfg.prefix }}Example);
}

void uninitialize_{{ config.lang.cfg.module_name }}_module(ModuleInitializationLevel p_level) {
	if (p_level != MODULE_INITIALIZATION_LEVEL_SCENE) {
		return;
	}
}

extern "C" {
				// Initialization.
				GDExtensionBool GDE_EXPORT {{ config.lang.cfg.module_name }}_library_init(GDExtensionInterfaceGetProcAddress p_get_proc_address, GDExtensionClassLibraryPtr p_library, GDExtensionInitialization *r_initialization) {
					godot::GDExtensionBinding::InitObject init_obj(p_get_proc_address, p_library, r_initialization);

					init_obj.register_initializer(initialize_{{ config.lang.cfg.module_name }}_module);
					init_obj.register_terminator(uninitialize_{{ config.lang.cfg.module_name }}_module);
					init_obj.set_minimum_library_initialization_level(MODULE_INITIALIZATION_LEVEL_SCENE);

					return init_obj.init();
				}
}
""",
    undefined=StrictUndefined,
)


@dataclass
class LangToGodotConfig(LangToConfig):
    """Configuration for Godot binding generation."""

    prefix: str = "gd_"
    """Prefix to add to generated Godot binding class names."""

    module_name: str = "example"
    """Name of the Godot module (used in register_types.{h,cpp})."""

    rules_h: list[str] = field(default_factory=lambda: [])
    """Additional rules for generating binding header files."""

    rules_cpp: list[str] = field(default_factory=lambda: [])
    """Additional rules for generating binding implementation files."""

    rules_xml: list[str] = field(default_factory=lambda: [])
    """Additional rules for generating XML documentation files."""

    def to_lang_to(self) -> "LangToGodot":
        return LangToGodot(self)
