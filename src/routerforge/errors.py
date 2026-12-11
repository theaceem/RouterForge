"""Exception types shared across RouterForge."""


class TransportError(Exception):
    """No connection to the router (network, port, timeout)."""


class AuthError(TransportError):
    """The router answers but rejected the password."""


class StageError(Exception):
    """A step failed. `msg` is user-facing, `hint` says what to do about it."""

    def __init__(self, msg, hint=""):
        super().__init__(msg)
        self.msg = msg
        self.hint = hint


class Cancelled(Exception):
    """The user pressed Stop."""
