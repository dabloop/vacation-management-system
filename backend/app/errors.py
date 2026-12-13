"""Domain errors raised by the service layer.

Services don't know about HTTP. They raise these, and one exception handler in
main.py maps them to status codes. That keeps business logic testable on its
own and makes error responses consistent: {"detail": "..."}.
"""


class DomainError(Exception):
    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    status_code = 404


class ConflictError(DomainError):
    """The request is valid, but conflicts with the current state (e.g. already decided)."""

    status_code = 409


class RuleViolationError(DomainError):
    """The input breaks a business rule (e.g. start date in the past)."""

    status_code = 422
