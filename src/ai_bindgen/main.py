"""Simple configuration for AI Bindgen."""
import logging
from mininterface import run
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm

from ai_bindgen.config import Config

def main(cfg: Config) -> None:
    """Main entry point for AI Bindgen."""
    import logging

    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)

    lang_from = cfg.lang_from()
    lang_to = cfg.lang_to()

    sorted_files = lang_from.file_processing_order(cfg.api_files)

    # Start generating bindings
    for api_file, _required_dep in tqdm(sorted_files, desc="Generating bindings"):
        cur_step = lang_to.first_step(api_file)
        while cur_step is not None:
            logger.info(f"Starting step '{cur_step.name}' for {api_file}")
            remaining_attempts = cfg.ai_config.max_retries
            while remaining_attempts > 0:
                instructions = cur_step.get_instructions()
                logger.debug(f"Instructions for step '{cur_step.name}' for {api_file}:\n{instructions}")
                generated_code = cfg.ai_config.generate_code(instructions)
                if cur_step.is_code_valid(generated_code):
                    logger.info(f"Step '{cur_step.name}' for {api_file} completed successfully.")
                    break
                else:
                    logger.warning(f"Step '{cur_step.name}' for {api_file} needs improvement.")
                    remaining_attempts -= 1
                    if remaining_attempts == 0:
                        logger.error(f"Step '{cur_step.name}' for {api_file} failed after maximum retries.")
                        raise RuntimeError(f"Failed to generate valid code for step '{cur_step.name}' in {api_file}")
            cur_step = cur_step.next_step()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    with logging_redirect_tqdm():
        config = run(Config, description="AI Bindgen - Generate language bindings using AI")
        if not isinstance(config.env, Config):
            raise ValueError(f"Invalid configuration type: {type(config.env)}")
        main(config.env)
