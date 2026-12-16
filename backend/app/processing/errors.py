"""Messages on these errors are shown to users, so they are fixed text only."""


class PermanentError(Exception):
    """Trying again will not help."""


class TransientError(Exception):
    """Worth trying again shortly."""


class NotConfigured(Exception):
    """Someone has to fix the setup first."""
