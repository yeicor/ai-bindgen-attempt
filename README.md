# AI Bindgen

A simple AI-powered tool to generate Godot GDExtension bindings from C++ headers using OpenAI-compatible APIs.

## Features

- Uses OpenAI-compatible APIs to generate Godot bindings
- Analyzes C++ headers with libclang
- Generates proper GDExtension .h and .cpp files
- Follows Godot best practices and conventions
- Works with OpenAI, local OpenAI-compatible servers (like Ollama), and other compatible APIs

## Installation

```bash
pip install -e .
```

You'll also need libclang installed:

```bash
# Ubuntu/Debian
sudo apt-get install libclang-dev

# macOS
brew install llvm
```

## Quick Start

1. Set your API key:
```bash
export OPENAI_API_KEY="your-key-here"
```

2. Generate bindings:
```bash
ai-bindgen generate my_header.h -o godot_bindings
```

## Usage

### Basic Generation

```bash
# Using OpenAI (default)
ai-bindgen generate MyClass.h -o output/

# Using a different model
ai-bindgen generate MyClass.h -o output/ --model gpt-3.5-turbo

# Using a local OpenAI-compatible server (like Ollama)
ai-bindgen generate MyClass.h -o output/ --base-url http://localhost:11434/v1 --model llama2
```

### With Configuration File

Create a config file:
```bash
ai-bindgen init-config config.yaml
```

Edit the config file:
```yaml
header_files:
  - "include/MyAPI.h"
output_dir: "godot_bindings"
include_dirs:
  - "include"
clang_args:
  - "-std=c++17"
ai_model: "gpt-4"
temperature: 0.1
class_prefix: ""
base_class: "RefCounted"
base_url: null  # For OpenAI-compatible APIs
api_key: null   # Optional API key override
```

Generate:
```bash
ai-bindgen generate -c config.yaml
```

### Advanced Options

```bash
ai-bindgen generate MyClass.h \
  --output godot_bindings \
  --model gpt-4 \
  --base-url http://localhost:11434/v1 \
  --api-key your-key \
  --temperature 0.1 \
  --include-dir include \
  --clang-arg "-std=c++17" \
  --class-prefix "My" \
  --base-class "RefCounted"
```

## Supported APIs

Any OpenAI-compatible API including:

- **OpenAI**: Default endpoint (requires `OPENAI_API_KEY`)
- **Local Ollama**: `--base-url http://localhost:11434/v1 --model llama2`
- **Other OpenAI-compatible services**: Just set the appropriate `--base-url`

## How It Works

1. **Parse C++ headers** with libclang to extract content
2. **Ask AI to generate** Godot wrapper header (.h) file
3. **Ask AI to generate** Godot implementation (.cpp) file
4. **Save** the generated files to output directory

The AI is provided with:
- The original C++ header content
- Godot GDExtension examples and best practices
- Context about Godot's binding patterns

## Example

Input C++ header (`math_utils.h`):
```cpp
class Calculator {
public:
    Calculator();
    ~Calculator();
    
    double add(double a, double b);
    double multiply(double a, double b);
    std::string getVersion() const;
};
```

Generated Godot header (`math_utils_wrapper.h`):
```cpp
#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/string.hpp>

#include "math_utils.h"

using namespace godot;

class Calculator : public RefCounted {
    GDCLASS(Calculator, RefCounted)

private:
    ::Calculator* native_ptr;
    bool owns_native;

protected:
    static void _bind_methods();

public:
    Calculator();
    virtual ~Calculator();

    double add(double a, double b);
    double multiply(double a, double b);
    String get_version() const;
};
```

## Commands

- `generate` - Generate Godot bindings
- `init-config` - Create sample config file
- `analyze` - Preview header content

## API Key Setup

### OpenAI
```bash
export OPENAI_API_KEY="sk-..."
```

### Local Ollama
No API key needed, just run:
```bash
ollama serve
ai-bindgen generate header.h --base-url http://localhost:11434/v1 --model llama2
```

### Other Services
Set the appropriate base URL and API key:
```bash
ai-bindgen generate header.h --base-url https://api.your-service.com/v1 --api-key your-key
```

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Format code
black src/ tests/
```

## License

MIT