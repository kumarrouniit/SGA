class ClaudeUnavailableError(Exception):
    """The Anthropic Claude API could not be reached."""


class ClaudeTimeoutError(Exception):
    """The Anthropic request exceeded its configured timeout."""


class ModelOutputError(Exception):
    """Claude returned content that does not satisfy the response contract."""


class InferenceBusyError(Exception):
    """Another inference is active and the single inference slot is occupied."""


class ClaudeAuthenticationError(Exception):
    """Anthropic rejected configured authentication."""


class ClaudeRateLimitError(Exception):
    """Anthropic rate-limited the request after bounded retries."""


class ClaudeBudgetExceededError(Exception):
    """The estimated or reconciled Claude cost exceeded the configured budget."""


class ClaudeConfigurationError(Exception):
    """The requested model, effort, or thinking combination is unsupported."""


class ClaudeSchemaError(ClaudeConfigurationError):
    """Anthropic rejected a structured-output schema as invalid."""
