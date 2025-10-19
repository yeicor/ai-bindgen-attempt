from pydantic_settings import BaseSettings, CliSubCommand
from ai_bindgen.origin.api import OriginConfig
from ai_bindgen.origin.cpp_naive import CppNaiveOriginConfig
from ai_bindgen.origin.cpp_clang import CppOriginConfig

class Registry[T](BaseSettings):
    @property
    def cmd(self) -> T:
        for field in getattr(self.__class__, "model_fields"):  # pyright: ignore[reportAny]
            res: T | None = getattr(self, field)  # pyright: ignore[reportAny]
            if res is not None:
                return res
        raise ValueError("No origin config type chosen")

class AllOriginConfigTypes(Registry[OriginConfig]):
    cpp: CliSubCommand[CppOriginConfig]
    cpp_naive: CliSubCommand[CppNaiveOriginConfig]
