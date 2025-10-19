import logging
import sys
from pydantic_settings import CliApp
from ai_bindgen.build.registry import AllBuildConfigTypes
from ai_bindgen.origin.registry import AllOriginConfigTypes
from ai_bindgen.target.registry import AllTargetConfigTypes

async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(name)s:%(lineno)d [%(levelname)s] %(message)s",
    )
    logger = logging.getLogger("ai_bindgen.main")

    # Split sys.argv into two parts using the special '//' separator
    args = sys.argv[1:]
    if "//" not in args:
        logger.error("You must separate the origin, target, and build config arguments with '//'.")
        sys.exit(1)

    parts: list[list[str]] = []
    current: list[str] = []
    for arg in args:
        if arg == "//":
            parts.append(current)
            current = []
        else:
            current.append(arg)
    parts.append(current)

    if len(parts) != 3:
        logger.error(f"Expected 3 argument sections separated by '//', but got {len(parts)}. Usage: origin_args // target_args // build_args")
        sys.exit(1)

    origin_args, target_args, build_args = parts

    logger.info(f"Parsing origin configuration... {origin_args}")
    origin_config = CliApp.run(AllOriginConfigTypes, cli_args=origin_args)

    logger.info(f"Parsing target configuration... {target_args}")
    target_config = CliApp.run(AllTargetConfigTypes, cli_args=target_args)

    logger.info(f"Parsing build configuration... {build_args}")
    build_config = CliApp.run(AllBuildConfigTypes, cli_args=build_args)

    logger.info("Starting origin analysis...")
    analysis = origin_config.cmd.analyze()
    logger.info("Analysis completed: %d items found.", len(analysis.dependencies))

    logger.info("Generating bindings...")
    await target_config.cmd.generate(analysis, build_config.cmd)
    logger.info("Bindings generation completed.")

    logger.info("Finished all steps successfully.")


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
