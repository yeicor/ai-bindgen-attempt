from functools import cached_property
import logging
from pathlib import Path
from dataclasses import dataclass
from openai.types.chat import ChatCompletionMessageParam
from typing_extensions import List, Optional

from ai_bindgen.langfrom.api import LangFrom
from ai_bindgen.langfrom.cpp import LangFromCpp
from ai_bindgen.langto.api import LangTo, LangToConfig, LangToGenStep
from urllib.request import urlopen
from jinja2 import Template

logger = logging.getLogger(__name__)

@dataclass
class LangToGodotConfig(LangToConfig):
    """Configuration for Godot binding generation."""

    prefix: str = "gd_"
    """Prefix to add to generated Godot binding class names."""

    module_name: str = "example"
    """Name of the Godot module (used in register_types.{h,cpp})."""

    def to_lang_to(self) -> 'LangToGodot':
        return LangToGodot(self)


class LangToGodot(LangTo):
    """Main class that asks AI to generate Godot bindings."""

    cfg: LangToGodotConfig
    """Configuration for Godot generation."""

    lang_from_cpp: Optional[LangFromCpp]
    """Reference to LangFromCpp for validation."""

    example_h: str
    example_cpp: str
    example_doc: str

    def __init__(self, cfg: LangToGodotConfig):
        self.cfg = cfg
        self.example_h = _grab_url_contents("https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/src/example.h")
        self.example_cpp = _grab_url_contents("https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/src/example.cpp")
        self.example_doc = _grab_url_contents("https://raw.githubusercontent.com/godotengine/godot-cpp/refs/heads/master/test/doc_classes/Example.xml")

    def _supports_from(self, lang_from: LangFrom) -> bool:
        if isinstance(lang_from, LangFromCpp):
            self.lang_from_cpp = lang_from
            return True
        return False

    def first_step(self, api_file: Path) -> Optional[LangToGenStep]:
        step = LangToGodotGenStep(self, api_file)
        return step


@dataclass
class FileGenerationConfig:
    """Configuration for each file type to generate."""
    file_name: str
    example_code: str
    lang: str
    requirements: List[str]
    description: str


class LangToGodotGenStep(LangToGenStep):
    """A single step in the Godot binding generation process."""

    lang: LangToGodot
    """Reference to the parent LangToGodot instance."""

    header_path: Path
    """Path to the original C++ header file."""

    step: int
    """Current step number (0: binding header, 1: binding implementation, 2: xml docs, 3: register_types.h, 4: register_types.cpp)."""

    diagnostics: List[str] = []
    """Diagnostics from the last code validation attempt (set after is_code_valid())."""

    def __init__(self, lang: LangToGodot, header_path: Path, step: int = 0):
        self.lang = lang
        self.header_path = header_path
        self.step = step
        self.diagnostics = []

    @property
    def name(self) -> str:
        return "Generate " + self.output_path.name

    @cached_property
    def output_path(self) -> Path:
        if self.step == 0:
            return self.lang.cfg.output_dir / (self.lang.cfg.prefix + self.header_path.stem + ".h")
        elif self.step == 1:
            return self.lang.cfg.output_dir / (self.lang.cfg.prefix + self.header_path.stem + ".cpp")
        elif self.step == 2:
            return self.lang.cfg.output_dir / (self.lang.cfg.prefix + self.header_path.stem + ".xml")
        elif self.step == 3:
            return self.lang.cfg.output_dir / "register_types.h"
        elif self.step == 4:
            return self.lang.cfg.output_dir / "register_types.cpp"
        else:
            raise ValueError(f"Unknown step {self.step}")

    @cached_property
    def _file_gen_config(self) -> FileGenerationConfig:
        if self.step == 0:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_h,
                lang='cpp',
                description='binding header file',
                requirements=[
                    'Create binding classes that inherit from RefCounted',
                    'Use GDCLASS macro for each binding class',
                    f'Add "{self.lang.cfg.prefix}" prefix to binding class names',
                    f'Include the original header file "{self.header_path.name}"',
                    'Add necessary Godot includes (godot_cpp/classes/, godot_cpp/core/class_db.hpp, etc.)',
                    'Declare binding methods for all public methods from original classes',
                    'Convert C++ types to Godot equivalents (std::string -> String, etc.)',
                    'Add _bind_methods() declaration',
                    'Add proper constructors/destructors',
                    'Add a private pointer to the original C++ object',
                    'Do NOT create wrapper classes - create direct bindings that expose original functionality',
                    'Each binding class should directly hold and manage the original C++ object'
                ]
            )
        elif self.step == 1:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_cpp,
                lang='cpp',
                description='binding implementation file',
                requirements=[
                    'Include the binding header file',
                    'Implement all binding class methods',
                    'Implement _bind_methods() to register all public methods with ClassDB::bind_method',
                    'Use D_METHOD for method binding',
                    'Convert between C++ and Godot types properly (String::utf8().get_data() for std::string, etc.)',
                    'Add proper error checking with ERR_FAIL_COND macros',
                    'Handle the original C++ object pointer correctly',
                    'Implement constructors that create the original object',
                    'Implement destructor that cleans up the original object',
                    'Delegate all method calls directly to the original C++ object',
                    'Do NOT add wrapper logic - directly expose original C++ functionality',
                    'Follow the exact patterns from the Godot example'
                ]
            )
        elif self.step == 2:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=self.lang.example_doc,
                lang='xml',
                description='documentation file',
                requirements=[
                    'Follow the exact structure and tags from the Godot example documentation',
                    'Document all classes and methods from the binding header',
                    'Use <class>, <method>, <property>, and other relevant tags',
                    'Provide clear and concise descriptions for each class and method',
                    'Include parameter and return value documentation where applicable',
                    'Ensure the XML is well-formed and valid according to Godot\'s documentation',
                    'Use proper naming conventions consistent with Godot\'s style',
                    'Include any relevant notes or warnings as needed',
                    'Document the original C++ classes and methods that are being bound',
                    'Follow the exact patterns from the Godot example'
                ]
            )
        elif self.step == 3:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=_register_types_h_template.render(),
                lang='cpp',
                description='register types header file',
                requirements=[
                    'Create proper header guards',
                    'Include necessary Godot headers',
                    'Declare initialize_gdextension_types() function',
                    'Declare uninitialize_gdextension_types() function',
                    'Follow standard C++ header conventions',
                    'Use proper include paths for Godot GDExtension'
                ]
            )
        elif self.step == 4:
            return FileGenerationConfig(
                file_name=self.output_path.name,
                example_code=_register_types_cpp_template.render(),
                lang='cpp',
                description='register types implementation file',
                requirements=[
                    'Include register_types.h and the binding header files',
                    'Implement initialize_gdextension_types() function',
                    'Implement uninitialize_gdextension_types() function',
                    'Register all binding classes using ClassDB::register_class<T>()',
                    'Follow the exact patterns from Godot GDExtension examples',
                    'Include proper error handling',
                    'Use correct module initialization patterns',
                    'Only include binding headers - do NOT include original C++ headers directly in register_types'
                ]
            )
        else:
            raise ValueError(f"Unknown step {self.step}")

    def get_instructions(self) -> List[ChatCompletionMessageParam]:
        # Read the original header content
        header_content = self.header_path.read_text()

        # Get previously generated files for context but don't use them as dependency
        binding_header = ""
        binding_cpp = ""
        previous_code = ""

        # Only provide context, not dependency
        if self.step >= 1:
            header_file = self.lang.cfg.output_dir / (self.lang.cfg.prefix + self.header_path.stem + ".h")
            if header_file.exists():
                binding_header = header_file.read_text()

        if self.step >= 2:
            cpp_file = self.lang.cfg.output_dir / (self.lang.cfg.prefix + self.header_path.stem + ".cpp")
            if cpp_file.exists():
                binding_cpp = cpp_file.read_text()

        # If we have diagnostics, get the previous code that failed
        if self.diagnostics and self.output_path.exists():
            previous_code = self.output_path.read_text()

        config = self._file_gen_config

        template_vars = {
            'config': config,
            'header_path': self.header_path,
            'header_content': header_content,
            'binding_header': binding_header,
            'binding_cpp': binding_cpp,
            'previous_code': previous_code,
            'diagnostics': self.diagnostics,
            'module_name': self.lang.cfg.module_name,
            'prefix': self.lang.cfg.prefix,
            'step': self.step
        }

        raw_prompt = _ask_ai_for_file_template.render(**template_vars)

        return [
            {"role": "system", "content": "You are an expert Godot GDExtension developer who creates direct bindings without wrapper complexity."},
            {"role": "user", "content": raw_prompt}
        ]

    def is_code_valid(self, generated_code: str) -> bool:
        # Write the generated code to the appropriate file
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(generated_code)
        logger.debug(f"Wrote generated code to {self.output_path}")

        # Clear previous diagnostics
        self.diagnostics = []

        # Check the diagnostics for C++ files using clang-based validation
        if self.step in [0, 1, 3, 4]:  # Header, implementation, and register_types files
            # Do basic C++ file validation
            if not generated_code.strip():
                self.diagnostics = ["Generated code is empty or not found"]
                return False

            # Check for basic C++ syntax requirements
            if self.step in [0, 3]:  # Header files
                if not any(guard in generated_code for guard in ['#ifndef', '#pragma once']):
                    self.diagnostics = ["Header file missing include guards"]
                    return False

            # Use clang-based validation if LangFromCpp is available
            if self.lang.lang_from_cpp is not None:
                clang_diagnostics = self.lang.lang_from_cpp.diagnostics(self.output_path)
                # Filter out warnings and only keep errors
                error_diagnostics = [diag for diag in clang_diagnostics if 'error:' in diag.lower()]
                if error_diagnostics:
                    self.diagnostics = error_diagnostics
                    return False

            # For register_types.cpp, ensure binding headers are included
            if self.step == 4:
                missing_headers = self._validate_binding_headers_included(generated_code)
                if missing_headers:
                    self.diagnostics = [f"Missing includes for binding headers: {', '.join(missing_headers)}"]
                    return False

        # For XML files, do basic validation
        elif self.step == 2:
            if not generated_code.strip().startswith('<?xml') and not generated_code.strip().startswith('<class'):
                self.diagnostics = ["Generated XML does not appear to be valid XML documentation"]
                return False

        return True

    def next_step(self) -> Optional['LangToGenStep']:
        if self.step >= 4:
            return None
        return LangToGodotGenStep(self.lang, self.header_path, self.step + 1)

    def _validate_binding_headers_included(self, register_cpp_content: str) -> List[str]:
        """Check that binding headers are included in register_types.cpp."""
        output_dir = self.lang.cfg.output_dir
        missing_headers = []

        if not output_dir.exists():
            return missing_headers

        # Find all generated binding header files
        for header_file in output_dir.glob(f"{self.lang.cfg.prefix}*.h"):
            if header_file.name == "register_types.h":
                continue

            header_name = header_file.name
            # Check if this header is included in the register_types.cpp content
            include_patterns = [
                f'#include "{header_name}"',
                f"#include '{header_name}'",
                f'#include <{header_name}>',
            ]

            if not any(pattern in register_cpp_content for pattern in include_patterns):
                missing_headers.append(header_name)

        return missing_headers

_ask_ai_for_file_template = Template("""
{% if step >= 3 %}
Create a Godot {{ config.description }} that registers all binding classes for the {{ module_name }} module.

{% else %}
Create a Godot {{ config.description }} that provides direct bindings for the original C++ classes.

IMPORTANT: Create direct bindings that expose the original C++ functionality without wrapper complexity.
Each binding class should:
- Inherit from RefCounted
- Hold a private pointer to the original C++ object
- Directly delegate method calls to the original object
- Handle type conversions between C++ and Godot
- NOT add any wrapper logic or intermediate abstraction

Original C++ header ({{ header_path.name }}):
```cpp
{{ header_content }}
```
{% endif %}

{% if binding_header %}
Generated binding header (for context only):
```cpp
{{ binding_header }}
```
{% endif %}

{% if binding_cpp %}
Generated binding implementation (for context only):
```cpp
{{ binding_cpp }}
```
{% endif %}

{% if diagnostics %}
Previously generated {{ config.description }}:
```{{ config.lang }}
{{ previous_code }}
```

The following diagnostics/errors were found with the previous code:
{% for diagnostic in diagnostics %}
- {{ diagnostic }}
{% endfor %}

Please fix these issues in the regenerated code.
{% endif %}

Here's an example of proper Godot GDExtension {{ config.description }}:
```{{ config.lang }}
{{ config.example_code }}
```

Requirements:
{% for req in config.requirements %}
{{ loop.index }}. {{ req }}
{% endfor %}

{% if step >= 3 %}
For register_types files:
- Module name: {{ module_name }}
- Prefix: {{ prefix }}
- Include all binding headers found in the output directory
- Register binding classes, NOT original C++ classes
{% endif %}

Generate only the {{ config.description }} content wrapped with triple backticks (```{{ config.lang }}).
""")


_register_types_h_template = Template("""#ifndef REGISTER_TYPES_H
#define REGISTER_TYPES_H

#include <godot_cpp/core/class_db.hpp>

using namespace godot;

void initialize_gdextension_types(ModuleInitializationLevel p_level);
void uninitialize_gdextension_types(ModuleInitializationLevel p_level);

#endif // REGISTER_TYPES_H""")


_register_types_cpp_template = Template("""#include "register_types.h"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/core/defs.hpp>
#include <godot_cpp/godot.hpp>

using namespace godot;

void initialize_gdextension_types(ModuleInitializationLevel p_level) {
    if (p_level != MODULE_INITIALIZATION_LEVEL_SCENE) {
        return;
    }

    // Register your binding classes here
    // Example: ClassDB::register_class<YourBindingClass>();
}

void uninitialize_gdextension_types(ModuleInitializationLevel p_level) {
    if (p_level != MODULE_INITIALIZATION_LEVEL_SCENE) {
        return;
    }

    // Clean up if needed
}

extern "C" {
    GDExtensionBool GDE_EXPORT example_library_init(GDExtensionInterfaceGetProcAddress p_get_proc_address, const GDExtensionClassLibraryPtr p_library, GDExtensionInitialization *r_initialization) {
        godot::GDExtensionBinding::InitObject init_obj(p_get_proc_address, p_library, r_initialization);

        init_obj.register_initializer(initialize_gdextension_types);
        init_obj.register_terminator(uninitialize_gdextension_types);
        init_obj.set_minimum_library_initialization_level(MODULE_INITIALIZATION_LEVEL_SCENE);

        return init_obj.init();
    }
}""")



def _grab_url_contents(url: str) -> str:
    """Helper to grab text content from a URL."""
    try:
        with urlopen(url) as response:
            return response.read().decode('utf-8')
    except Exception as e:
        logger.error(f"Failed to fetch content from {url}: {e}")
        return "/* Could not fetch example content. */"
