# Global cache directory that persists across Python executions but not reboots
import hashlib
from mininterface.facet import Path
import logging
import tempfile
from urllib.request import urlopen

logger = logging.getLogger(__name__)


_cache_dir = None


def get_cache_dir():
    """Get or create the cache directory that persists across Python executions."""
    global _cache_dir
    if _cache_dir is None:
        # Use a fixed cache directory in temp that persists across executions
        cache_base = Path(tempfile.gettempdir()) / "ai_bindgen_cache"
        cache_base.mkdir(exist_ok=True)
        _cache_dir = str(cache_base)
    return _cache_dir


def grab_url_contents_cached(url: str) -> str:
    """Helper to grab text content from a URL with disk caching."""
    # Create cache key from URL hash
    url_hash = hashlib.md5(url.encode("utf-8")).hexdigest()
    cache_file = Path(get_cache_dir()) / f"{url_hash}.cache"

    # Try to load from cache first
    if cache_file.exists():
        try:
            return cache_file.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to read cache file {cache_file}: {e}")

    # Fetch from URL if not in cache
    try:
        with urlopen(url) as response:
            if response.status != 200:
                raise ValueError(f"HTTP error {response.status} for URL {url}")
            content = response.read().decode("utf-8")

        # Save to cache
        try:
            cache_file.write_text(content, encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to write cache file {cache_file}: {e}")

        return content
    except Exception as e:
        logger.error(f"Failed to fetch content from {url}: {e}")
        return "/* Could not fetch example content. */"
