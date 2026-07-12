"""Shared logger factory used across every RunwayAI module.

Replaces ad hoc print()/no-logging with one consistent format. Import
get_logger(__name__) at the top of any module instead of configuring
logging locally.
"""
import logging

# Root logger stays at WARNING — suppresses noisy third-party libs
# (openai, httpcore, boto3, urllib3, etc.)
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger.

    RunwayAI's own loggers run at DEBUG — only third-party libraries are
    suppressed by the root WARNING level configured above.
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    return logger
