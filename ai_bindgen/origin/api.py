import logging
import os
import hashlib
from pydantic import BaseModel
from ai_bindgen.origin.api_result import OriginAnalysis

logger = logging.getLogger(__name__)


CACHE_DIR = "." + __name__


class OriginConfig(BaseModel):
    """Configuration for source language analysis (common API)."""

    inputs: list[str]
    """List of glob patterns for input files or directories."""

    def _run_analysis(self) -> OriginAnalysis:
        """Run the analysis based on the configuration."""
        raise NotImplementedError("Analysis not implemented yet.")

    def analyze(self) -> OriginAnalysis:
        """Perform analysis and return the result."""
        logger.info("Checking analysis cache directory (%s)...", CACHE_DIR)
        os.makedirs(CACHE_DIR, exist_ok=True)
        config_str = str(self).encode("utf-8")
        config_hash = hashlib.sha256(config_str).hexdigest()
        cache_path = os.path.join(CACHE_DIR, f"{config_hash}.pkl")

        if os.path.exists(cache_path):
            logger.warning("Loading cached analysis result...")
            return OriginAnalysis.load(cache_path)

        logger.info("Starting analysis...")
        result = self._run_analysis()

        logger.info("Analysis completed. Caching result...")
        result.save(cache_path)

        logger.info(f"Cached analysis result at %s", cache_path)
        return result
