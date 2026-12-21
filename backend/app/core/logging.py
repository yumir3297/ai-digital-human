from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar


_private_provider_request = ContextVar("private_provider_request", default=False)


class _PrivateProviderFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _private_provider_request.get()


_private_provider_filter = _PrivateProviderFilter()


@contextmanager
def private_provider_http_logs():
    # Filters belong to the emitting loggers, not their handlers: this also
    # covers host-configured handlers and propagation-disabled client loggers.
    for name in (
        "httpx", "httpcore.connection", "httpcore.http11", "httpcore.http2",
        "httpcore.proxy", "httpcore.socks",
    ):
        logging.getLogger(name).addFilter(_private_provider_filter)
    token = _private_provider_request.set(True)
    try:
        yield
    finally:
        _private_provider_request.reset(token)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)

