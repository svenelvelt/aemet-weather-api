"""Failures talking to AEMET, each marked as worth retrying or not, and as an outage or not."""

from aemet_weather.ports import InvalidSourceResponseError, SourceError


class AemetError(SourceError):
    """Base for every failure talking to AEMET."""


class AemetInvalidResponseError(AemetError, InvalidSourceResponseError):
    """AEMET answered with something we cannot parse or trust."""


class AemetUnavailableError(AemetError):
    """AEMET timed out, refused the connection or answered with a server error."""

    retryable = True
    outage = True


class AemetRateLimitedError(AemetError):
    """AEMET rejected the call because its request quota was used up.

    Not retryable: the quota resets on the clock minute, so a retry seconds
    later is refused again, and refused calls still count against the quota.
    """

    outage = True


class AemetDataExpiredError(AemetError):
    """The short-lived `datos` link expired before it was fetched; step one must be redone."""

    retryable = True


class AemetAuthError(AemetError):
    """AEMET rejected the API key: a configuration problem on our side.

    An outage: every call would fail the same way until the key is fixed.
    """

    outage = True


class AemetBadRequestError(AemetError):
    """AEMET rejected the request itself, so sending it again cannot help."""
