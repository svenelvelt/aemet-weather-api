"""Failures talking to AEMET, each marked as worth retrying or not."""

from typing import ClassVar


class AemetError(Exception):
    """Base for every failure talking to AEMET."""

    retryable: ClassVar[bool] = False


class AemetInvalidResponseError(AemetError):
    """AEMET answered with something we cannot parse or trust."""
