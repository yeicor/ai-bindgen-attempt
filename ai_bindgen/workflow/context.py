from dataclasses import dataclass


@dataclass
class Context:
    """Holds context information for the binding generation workflow."""

    config: "Config"  # pyright: ignore[reportUndefinedVariable]
