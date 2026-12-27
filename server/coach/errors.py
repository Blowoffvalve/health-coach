"""Why a request is refused."""


class ApiError(Exception):
    """`field`: the one that was wrong, if the message starts with its name."""

    def __init__(self, status: int, message: str, field: str | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.field = field
