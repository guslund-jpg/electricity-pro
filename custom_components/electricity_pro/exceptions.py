"""Expected domain validation failures, independent of Home Assistant."""


class ActionValidationError(ValueError):
    """Keep the existing ValueError message with an explicit action translation key."""

    def __init__(self, message: str, *, translation_key: str) -> None:
        """Identify a known failure without inferring its meaning from its text."""
        super().__init__(message)
        self.translation_key = translation_key
