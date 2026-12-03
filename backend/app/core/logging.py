import logging
import sys

from app.core.config import settings


def configure_logging() -> None:
    logging.basicConfig(
        level=settings.LOG_LEVEL.upper(),
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    # Avoid logging request bodies / personal data from third-party libs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
