"""Failures talking to AEMET, each marked as worth retrying or not."""

from typing import ClassVar


class AemetError(Exception):
    """Base for every failure talking to AEMET."""

    retryable: ClassVar[bool] = False


class AemetInvalidResponseError(AemetError):
    """AEMET answered with something we cannot parse or trust."""


class AemetUnavailableError(AemetError):
    """AEMET timed out, refused the connection or answered with a server error."""

    retryable = True


class AemetRateLimitedError(AemetError):
    """AEMET rejected the call because its request quota was used up.

    Not retryable: the quota resets on the clock minute, so a retry seconds
    later is refused again, and refused calls still count against the quota.
    """


class AemetDataExpiredError(AemetError):
    """The short-lived `datos` link expired before it was fetched; step one must be redone."""

    retryable = True


class AemetAuthError(AemetError):
    """AEMET rejected the API key: a configuration problem on our side."""


class AemetBadRequestError(AemetError):
    """AEMET rejected the request itself, so sending it again cannot help."""
