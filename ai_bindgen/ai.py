from dataclasses import dataclass
import os

from mininterface.tag.select_tag import Iterable
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam
import logging

logger = logging.getLogger(__name__)


@dataclass
class AIConfig:
    """Configuration for AI model and API."""

    model: str = "gpt-4.1"
    """AI model name"""

    base_url: str = ""
    """Base URL for OpenAI-compatible API"""

    api_key: str = os.getenv("OPENAI_API_KEY", "")
    """API key"""

    temperature: float = 0.1
    """AI temperature"""

    seed: int = 42
    """Random seed for reproducibility"""

    max_retries: int = 100
    """Maximum number of attempts for generating valid code for a single API file.

    Note that generators may require multiple fixed attempts per API file, e.g., when generating multiple files one per attempt."""

    def generate_code(
        self, messages: Iterable[ChatCompletionMessageParam]
    ) -> str:
        if not hasattr(self, "_client"):
            logger.info(
                f"Initializing OpenAI client with model={self.model}, base_url={self.base_url or 'OpenAI'}, temperature={self.temperature}, seed={self.seed}"
            )
            self._client = OpenAI(
                api_key=self.api_key, base_url=self.base_url or None
            )

        logger.debug(f"Sending messages to AI: {messages}")
        response = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=self.temperature,
            seed=self.seed,
        )
        raw = response.choices[0].message.content or ""
        logger.debug(f"AI raw response: {raw}")

        # Extract code block if present (supporting multiple formats)
        code = raw  # Default to entire response (unlikely to be correct)
        if "```" in code:
            parts = code.split("```")
            code = parts[1]
            # Strip language if present
            if "\n" in code:
                first_line = code.split("\n", 1)[0]
                if all(c.isalpha() or c in ("+", "#") for c in first_line):
                    code = code.split("\n", 1)[1]
        if "<code>" in code and "</code>" in code:
            code = code.split("<code>", 1)[1].split("</code>", 1)[0]
        code = code.strip()

        logger.debug(f"Extracted code: {code}")
        return code
