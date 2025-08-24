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
        step: Optional[LangToGodotGenStep] = LangToGodotGenStep(self, api_file)
        # In keep mode, detect already generated files and skip their generation steps
        if self.cfg.old_files == HandleOldFilesOption.keep:
            while step is not None and step.output_path.exists():
                logger.info(
                    f"Skipping already existing {step.output_path} in keep mode."
                )
                step = step.delta_step(1, keep_diagnostics=False)
        return step  # May be None if all steps were skipped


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

    def __init__(
        self,
        lang: LangToGodot,
        header_path: Path,
        step: GodotGenStep = GodotGenStep.HEADER,
    ):
        self.lang = lang
        self.header_path = header_path
        self.step = step
        self.diagnostics = []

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
        else:
            raise ValueError(f"Unknown step {self.step}")

    @cached_property
    def file_gen_config(self) -> FileGenerationConfig:
        if self.step == GodotGenStep.HEADER:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_h,
                lang="cpp",
                description="binding header file",
                rules=[
                    "Create binding classes that inherit from RefCounted.",
                    f'Add "{self.lang.cfg.prefix}" prefix to binding class names.',
                    f'Include the original header file "{self.header_path.name}".',
                    "Add necessary Godot includes (godot_cpp/classes/*, godot_cpp/core/class_db.hpp, etc.).",
                    "Declare binding methods for all public methods from original classes.",
                    "Convert C++ types to Godot equivalents (std::string -> String, etc.).",
                    "Instead of String &, use simply String.",
                    "Avoid generating methods for templates."
                    "Add _bind_methods() declaration.",
                    "Do NOT define anything in the header, leave that for the implementation file that is done after."
                    "Protect the whole generated header file with a custom ifndef guard."
                    "Do NOT add guards when including the original header or wrap the whole binding with an ifdef of the header file, use normal C++ conventions."
                    "Enums must always be linked to a class, just like in the example, so create a dummy one if needed."
                    "Convert constructors to methods called new_ and a implement the destructor too. The constructors are NOT static but they are bound statically within godot.",
                    "Protect any wrapper class with the same preprocessor directives found in the original header.",
                    "Use a private pointer to the original C++ object.",
                    "If a class is useless for whatever reason (i.e. no callable methods from Godot other than constructor), do NOT create a wrapper."
                    "If you publish an enum and a method uses it, you should use it directly instead of int.",
                    "Keep the API as close as possible to the original, only following conventions like snake case naming for methods and PascalCase for classes.",
                    "Keep the documentation as is, unless there is an additional note important for these bindings.",
                    # SPECIFIC TO OPENCASCADE (For testing, should be moved to user-defined rules)
                    "Do NOT add any _HeaderFile include guards",  # It sometimes tries to disable all code with these...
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
                    "Implement all methods by converting types and calling the original methods.",
                    "Implement _bind_methods() to register all public methods. Remember to always perform a cast for the method type to avoid overload resolution errors.",
                    "Catch all exceptions and convert to helpful and safe errors."
                    "Use ERR_PRINT_ED(m_msg) macros. There is also ERR_FAIL_NULL_V_MSG(m_param, m_retval, m_msg), ERR_FAIL_COND_V_MSG(m_cond, m_retval, m_msg) and similar that should be used where appropriate.",
                    "Delegate all method calls to the original C++ object. Only do minimal conversions of argument and return types when required, for a close to original API binding.",
                    "VariantInternal::get_packed_byte_array does not exist, use VariantInternal::get_byte_array instead.",
                    "Protect any wrapper class with the same preprocessor directives found in the original header."
                    # SPECIFIC TO OPENCASCADE (For testing, should be moved to user-defined rules)
                    "The exception hierarchy for OpenCASCADE uses Standard_Failure from Standard_Failure.hxx",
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
                    "Follow the exact structure and tags from the Godot example documentation.",
                    "Document all classes and methods from the binding header.",
                    "Use <class>, <method>, <property>, and other relevant tags.",
                    "Include parameter and return value documentation where applicable.",
                    "Ensure the XML is well-formed and valid according to Godot's documentation.",
                    "The documentation should, for the most part, be the same as the one provided by the original header.",
                    "You should also include any relevant notes or warnings related to this binding as needed.",
                    "Document the original C++ classes and methods that are being bound.",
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
                    "Add the classes of the provided header bindings using the correct macros.",
                    "Do not remove anything even if you don't recognize the other headers or classes, only add lines.",
                ],
            )
        else:
            raise ValueError(f"Unknown step {self.step}")

    def get_instructions(self) -> List[ChatCompletionMessageParam]:
        gen_wrapper_h_path = Path("")
        gen_wrapper_h = ""
        if self.step.value >= GodotGenStep.IMPLEMENTATION.value:
            gen_wrapper_h_path = self.output_path_for_step(GodotGenStep.HEADER)
            if gen_wrapper_h_path.exists():
                gen_wrapper_h = gen_wrapper_h_path.read_text()

        gen_wrapper_cpp_path = Path("")
        gen_wrapper_cpp = ""
        if self.step.value >= GodotGenStep.XML_DOC.value:
            gen_wrapper_cpp_path = self.output_path_for_step(
                GodotGenStep.IMPLEMENTATION
            )
            if gen_wrapper_cpp_path.exists():
                gen_wrapper_cpp = gen_wrapper_cpp_path.read_text()

        gen_code_with_diagnostics = ""
        if self.diagnostics and self.output_path.exists():
            gen_code_with_diagnostics = self.output_path.read_text()

        gen_register_types_cpp_path = Path("")
        gen_register_types_cpp = ""
        if (
            self.step.value >= GodotGenStep.REGISTER_TYPES.value
        ):  # Note: not +1 like others (this is an edit!)
            gen_register_types_cpp_path = self.output_path_for_step(
                GodotGenStep.REGISTER_TYPES
            )
            gen_register_types_cpp = self.output_path.read_text()

        self.file_gen_config
        template_vars = {
            "config": self.__dict__,
            "context": {
                "header": {
                    "name": self.header_path.name,
                    "content": self.header_path.read_text(),
                },
                "gen_wrapper_h": {
                    "name": gen_wrapper_h_path.name,
                    "content": gen_wrapper_h,
                },
                "gen_wrapper_cpp": {
                    "name": gen_wrapper_cpp_path.name,
                    "content": gen_wrapper_cpp,
                },
                "gen_code_with_diagnostics": {
                    "content": gen_code_with_diagnostics,
                },
                "gen_register_types_cpp": {
                    "name": gen_register_types_cpp_path.name,
                    "content": gen_register_types_cpp,
                },
            },
            "GO_BACK_STEP_CMD": GO_BACK_STEP_CMD,
        }

        raw_prompt = _ask_ai_for_file_template.render(**template_vars)

        return [
            {
                "role": "system",
                "content": "You are an expert Godot GDExtension developer.",
            },
            {"role": "user", "content": raw_prompt},
        ]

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

        if (
            GO_BACK_STEP_CMD in generated_code
        ):  # Allow the AI to go back to a previous step if it realizes something!
            logger.info(
                f"AI requested to go back a step from {self.step.name} for {self.output_path}."
            )
            delta_step = -1
        elif not self._is_code_valid(
            generated_code
        ):  # Invalid code, retry same step
            delta_step = 0
        else:  # Valid code, go to next step
            delta_step = 1
        return self.delta_step(delta_step, keep_diagnostics=delta_step <= 0)

    def _is_code_valid(self, generated_code: str) -> bool:
        # Write the generated code to the appropriate file
        self.output_path.write_text(generated_code)
        logger.debug(f"Wrote generated code to {self.output_path}")

        # Clear previous diagnostics
        self.diagnostics = []

        # Check the diagnostics for C++ files using clang-based validation
        if self.step in [
            GodotGenStep.HEADER,
            GodotGenStep.IMPLEMENTATION,
            GodotGenStep.REGISTER_TYPES,
        ]:  # C++ files
            # Do basic C++ file validation
            if not generated_code.strip():
                self.diagnostics.append("Generated code is empty or not found")

            # Check for basic C++ syntax rules
            if self.step in [
                GodotGenStep.HEADER,
                GodotGenStep.REGISTER_TYPES,
            ]:  # Header files
                if not any(guard in generated_code for guard in ["#ifndef"]):
                    self.diagnostics.append(
                        "Header file missing include guards (use ifndef instead of pragma)"
                    )

            # For register_types.cpp, ensure binding headers are included
            if self.step == GodotGenStep.REGISTER_TYPES:
                missing_headers = self._validate_binding_headers_included(
                    generated_code
                )
                if missing_headers:
                    self.diagnostics.append(
                        f"Missing includes for binding headers: {', '.join(missing_headers)}"
                    )

        # For XML files, do basic validation
        elif self.step == GodotGenStep.XML_DOC:
            if not generated_code.strip().startswith(
                "<?xml"
            ) and not generated_code.strip().startswith("<class"):
                self.diagnostics.append(
                    "Generated XML does not appear to be valid XML documentation"
                )

        # Lastly, rebuild the project and report any errors on failure. FIXME: ignore warnings for now?
        if len(self.diagnostics) == 0:  # It is slow, so avoid if possible
            bd = self.lang.cfg.build_diagnostic()
            if bd:
                self.diagnostics.append(bd)

        return len(self.diagnostics) == 0

    def delta_step(
        self, step_diff: int, keep_diagnostics: bool
    ) -> Optional["LangToGodotGenStep"]:
        if step_diff == 0:
            return self
        next_step_value = self.step.value + step_diff
        if next_step_value == GodotGenStep.REGISTER_TYPES.value + 1:
            return None
        new_step = LangToGodotGenStep(
            self.lang, self.header_path, GodotGenStep(next_step_value)
        )
        if keep_diagnostics:
            new_step.diagnostics = self.diagnostics
        return new_step

    def _validate_binding_headers_included(
        self, register_cpp_content: str
    ) -> List[str]:
        """Check that binding headers are included in register_types.cpp."""
        output_dir = self.lang.cfg.output_dir
        missing_headers = []

        if not output_dir.exists():
            return missing_headers

        # Find all generated binding header files
        for header_file in output_dir.glob(f"{self.lang.cfg.prefix}*.hxx"):
            if header_file.name == "register_types.hxx":
                continue

            header_name = header_file.name
            # Check if this header is included in the register_types.cpp content
            include_patterns = [
                f'#include "{header_name}"',
                f"#include '{header_name}'",
                f"#include <{header_name}>",
            ]

            if not any(
                pattern in register_cpp_content for pattern in include_patterns
            ):
                missing_headers.append(header_name)

        return missing_headers


_ask_ai_for_file_template = Template(
    """You are creating a Godot GDExtension wrapper that provides direct bindings for the original C++ classes.
Your answer to this message will be a complete file that is a small part of those generated bindings.

Original C++ header ({{ context.header.name }}):
```cpp
{{ context.header.content }}
```

{% if context.gen_wrapper_h.name -%}
You already generated the following code ({{ context.gen_wrapper_h.name }}):
```cpp
{{ context.gen_wrapper_h.content }}
```
{%- endif %}

{% if context.gen_wrapper_cpp.name -%}
You also already generated the following code ({{ context.gen_wrapper_cpp.name }}):
```cpp
{{ context.gen_wrapper_cpp.content }}
```
{%- endif %}

Your next task is to generate the {{ config.file_gen_config.description }} ({{ config.file_gen_config.file_name }}).

Here is an example of the desired output for an unrelated header file:
```{{ config.file_gen_config.lang }}
{{ config.file_gen_config.example_code }}
```
Ignore the copyright and other comments of this example, the documentation should be from the original header.

{% if context.gen_register_types_cpp.name -%}
The current state of {{ context.gen_register_types_cpp.name }} is:
```cpp
{{ context.gen_register_types_cpp.content }}
```
{%- endif %}

Your must follow the style of the example while also conforming to these task rules exactly:
{% for req in config.file_gen_config.rules -%}
{{ loop.index }}. {{ req }}
{%- endfor %}

Generate only the {{ config.file_gen_config.description }} ({{ config.file_gen_config.file_name }}) content wrapped with triple backticks (```{{ config.file_gen_config.lang }}). No need for explanations.

{% if config.diagnostics -%}
While performing the previously defined task, you generated the following code:
```{{ config.file_gen_config.lang }}
{{ context.gen_code_with_diagnostics }}
```

However, the following issues were found with the generated code:
{% for diagnostic in config.diagnostics -%}
- {{ diagnostic }}
{%- endfor %}

Please fix these issues and write the full contents of the valid file.
If you realize you made a mistake in a previous step, you can go back to it by including the special command "{{ GO_BACK_STEP_CMD }}" anywhere in the code. This will take you back one step, and you will have to regenerate that file first.
{%- endif %}""",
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
