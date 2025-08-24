"""Simple configuration for AI Bindgen."""

import logging
from typing import Optional
from mininterface import run
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm
from ai_bindgen.config import Config
from ai_bindgen.langto.api import LangToGenStep
from pathlib import Path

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
    sorted_files, expected_length_get = lang_from.file_processing_order()
    with logging_redirect_tqdm():
        pbar = tqdm(sorted_files, desc="Generating bindings", position=1)
        for api_file, _ in pbar:
            if expected_length_get() is not None:
                pbar.total = expected_length_get()
                pbar.refresh()
            cur_step = lang_to.first_step(api_file)
            remaining_attempts = cfg.ai_config.max_retries
            while cur_step is not None:
                status = f"Step '{cur_step.name}' (attempt {cfg.ai_config.max_retries - remaining_attempts + 1}/{cfg.ai_config.max_retries})"
                logger.debug(status)
                pbar.set_description("Generating bindings: " + status)
                cur_step = _gen_step(
                    cfg, cur_step, remaining_attempts, api_file
                )
                # Count as an attempt even if we go to a next step (finishing exits immediately)
                remaining_attempts -= 1


def _gen_step(
    cfg: Config,
    cur_step: LangToGenStep,
    remaining_attempts: int,
    api_file: Path,
) -> Optional[LangToGenStep]:
    next_step: Optional[LangToGenStep] = None
    if remaining_attempts == 0:
        raise RuntimeError(
            f"Failed to generate valid code for step '{cur_step.name}' for {api_file}"
        )
    instructions = cur_step.get_instructions()
    logger.debug(
        f"Instructions for step '{cur_step.name}' for {api_file}:\n{instructions}"
    )
    generated_code = cfg.ai_config.generate_code(instructions)
    logger.debug(
        f"Generated code for step '{cur_step.name}' for {api_file}:\n{generated_code}"
    )
    next_step = cur_step.check_code_valid_and_get_next_step(generated_code)
    logger.info(
        f"Next step after '{cur_step.name}': {next_step.name if next_step else 'None (done)'}"
    )
    return next_step


if __name__ == "__main__":
    logger = logging.getLogger(__name__)
    config = run(
        Config, description="AI Bindgen - Generate language bindings using AI"
    )
    # logger.debug(f"Configuration: {config.env}")
    if not isinstance(config.env, Config):
        raise ValueError(f"Invalid configuration type: {type(config.env)}")
    main(config.env)
