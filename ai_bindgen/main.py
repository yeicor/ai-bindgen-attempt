"""Simple configuration for AI Bindgen."""

import logging
from mininterface import run
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
from ai_bindgen.config import Config
from ai_bindgen.langto.api import LangToGenStep

logger = logging.getLogger(__name__)


def main(cfg: Config) -> None:
    """Main entry point for AI Bindgen."""
    lang_from = cfg.lang_from()
    lang_to = cfg.lang_to()
    if not lang_to.supports_from(lang_from):
        raise ValueError(
            f"Target language generation {type(lang_to)} does not support source language analysis {type(lang_from)}"
        )

    # Start generating bindings
    sorted_files = lang_from.file_processing_order()
    with logging_redirect_tqdm():
        for api_file, _ in tqdm(sorted_files, desc="Generating bindings"):
            cur_step = lang_to.first_step(api_file)
            while cur_step is not None:
                logger.info(f"Starting step '{cur_step.name}' for {api_file}")
                _gen_step(cfg, cur_step, str(api_file))
                cur_step = cur_step.next_step()


def _gen_step(cfg: Config, cur_step: LangToGenStep, api_file: str) -> None:
    remaining_attempts = cfg.ai_config.max_retries
    while remaining_attempts > 0:
        instructions = cur_step.get_instructions()
        logger.debug(
            f"Instructions for step '{cur_step.name}' for {api_file}:\n{instructions}"
        )
        generated_code = cfg.ai_config.generate_code(instructions)
        if cur_step.is_code_valid(generated_code):
            logger.info(f"Step '{cur_step.name}' completed successfully.")
            break
        else:
            logger.warning(f"Step '{cur_step.name}' needs improvement.")
            remaining_attempts -= 1
            if remaining_attempts == 0:
                logger.error(
                    f"Step '{cur_step.name}' failed after maximum retries."
                )
                raise RuntimeError(
                    f"Failed to generate valid code for step '{cur_step.name}' for {api_file}"
                )


if __name__ == "__main__":
    logger = logging.getLogger(__name__)
    config = run(
        Config, description="AI Bindgen - Generate language bindings using AI"
    )
    # logger.debug(f"Configuration: {config.env}")
    if not isinstance(config.env, Config):
        raise ValueError(f"Invalid configuration type: {type(config.env)}")
    main(config.env)
