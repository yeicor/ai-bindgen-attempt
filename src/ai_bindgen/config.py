
from pathlib import Path
from typing import List
from ai_bindgen.ai import AIConfig
from ai_bindgen.langfrom.api import LangFrom, LangFromConfig
from ai_bindgen.langfrom.cpp import LangFromCppConfig
from ai_bindgen.langfrom.multi import LangFromMultiple
from ai_bindgen.langto.godot import LangToGodotConfig
from ai_bindgen.langto.multi import LangToMultiple
from src.ai_bindgen.langto.api import LangTo, LangToConfig
from dataclasses import dataclass



@dataclass
class Config:
    """Configuration for AI Bindgen."""

    api_files: List[Path]
    """List of API files to generate bindings for (e.g. C++ headers)."""

    ai_config: AIConfig
    """AI configuration."""

    # In order to support nice auto-CLI with mininterface, we set up all language configs here (but they can be enabled/disabled via a property in each of them)
    lang_from_cpp: LangFromCppConfig
    """Configuration for the source language analysis (C++)."""

    lang_to_godot: LangToGodotConfig
    """Configuration for the target language generation (Godot)."""

    def lang_from(self) -> LangFrom:
        """Return list of enabled source language configurations."""
        cfgs = [attr for attr in self.__dict__.values() if isinstance(attr, LangFromConfig)]
        langs = [cfg.to_lang_from() for cfg in cfgs if cfg.enabled]
        if not langs:
            raise ValueError("No source language configured (at least one LangFromConfig must be enabled).")
        if len(langs) == 1:
            return langs[0]
        return LangFromMultiple([cfg for cfg in langs])

    def lang_to(self) -> LangTo:
        """Return list of enabled target language configurations."""
        cfgs = [attr for attr in self.__dict__.values() if isinstance(attr, LangToConfig)]
        langs = [cfg.to_lang_to() for cfg in cfgs if cfg.enabled]
        if not langs:
            raise ValueError("No target language configured (at least one LangToConfig must be enabled).")
        if len(langs) == 1:
            return langs[0]
        return LangToMultiple(langs)
