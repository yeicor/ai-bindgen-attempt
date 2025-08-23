# Changelog

All notable changes to AI Bindgen will be documented in this file.

## [0.2.0] - 2024-12-19

### 🚀 Major Simplification
- **BREAKING**: Removed support for multiple AI providers (Anthropic, Ollama via langchain)
- **BREAKING**: Removed langchain dependency entirely
- Simplified to use OpenAI-compatible APIs only via the official `openai` Python client

### ✨ Features
- Direct OpenAI API integration using the official `openai` client
- Support for any OpenAI-compatible API endpoint via `--base-url` option
- Simplified CLI with fewer options and clearer documentation
- Works with local Ollama servers using OpenAI-compatible endpoints
- Streamlined configuration format

### 🔧 Changes
- CLI now uses `--base-url` and `--api-key` instead of `--provider`
- Configuration file supports `base_url` and `api_key` fields
- Removed complex provider selection logic
- Updated documentation to focus on OpenAI-compatible usage patterns

### 📦 Dependencies
- Removed: `langchain-core`, `langchain-openai`, `langchain-anthropic`, `langchain-community`
- Added: `openai>=1.0.0`
- Kept: `libclang`, `click`, `pydantic`, `pyyaml`

### 🏃 Migration Guide
If you were using the previous version:

**Before:**
```bash
ai-bindgen generate header.h --provider openai --model gpt-4
ai-bindgen generate header.h --provider anthropic --model claude-3-sonnet
ai-bindgen generate header.h --provider ollama --model llama2
```

**After:**
```bash
# OpenAI (default)
ai-bindgen generate header.h --model gpt-4

# Local Ollama with OpenAI-compatible endpoint
ai-bindgen generate header.h --base-url http://localhost:11434/v1 --model llama2

# Other OpenAI-compatible services
ai-bindgen generate header.h --base-url https://api.your-service.com/v1 --api-key your-key
```

### 🎯 Core Concept
The tool now focuses on its core purpose:
1. Parse C++ headers with libclang
2. Use AI (OpenAI-compatible) to generate Godot GDExtension bindings
3. Save generated .h and .cpp files

This simplification makes the tool easier to understand, maintain, and use while supporting the most common use cases through OpenAI-compatible APIs.

## [0.1.0] - 2024-12-19

### Initial Release
- Multi-provider AI support via langchain
- C++ header parsing with libclang
- Godot GDExtension binding generation
- CLI interface with configuration files
- Support for OpenAI, Anthropic, and Ollama providers