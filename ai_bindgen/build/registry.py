from pydantic_settings import CliSubCommand
from ai_bindgen.build.api import BuildConfig
from ai_bindgen.build.cmake import CMakeBuildConfig
from ai_bindgen.origin.registry import Registry


class AllBuildConfigTypes(Registry[BuildConfig]):
    cmake: CliSubCommand[CMakeBuildConfig]
