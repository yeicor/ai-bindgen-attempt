from pydantic_settings import CliSubCommand
from ai_bindgen.origin.registry import Registry
from ai_bindgen.target.api import TargetConfig
from ai_bindgen.target.godot import GodotTargetConfig

class AllTargetConfigTypes(Registry[TargetConfig]):
    godot: CliSubCommand[GodotTargetConfig]
