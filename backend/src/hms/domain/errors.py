class DomainError(Exception):
    """Stable domain error with a public reason code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class InvalidInput(DomainError):
    """The input breaks a value or aggregate rule."""


class Conflict(DomainError):
    """The command is incompatible with current state."""


class HiddenResource(DomainError):
    """The record is missing or outside the actor's scope."""


class Forbidden(DomainError):
    """The actor cannot use this operation."""
