"""Standard structured error codes for LoomCast services and MCP server."""

VALIDATION_ERROR = "VALIDATION_ERROR"
COUPLING_VIOLATION = "COUPLING_VIOLATION"
ILL_CONDITIONED_FIT = "ILL_CONDITIONED_FIT"
CONFLICT_OR_EXISTS = "CONFLICT_OR_EXISTS"
READONLY_BUILTIN = "READONLY_BUILTIN"
SANDBOX_VIOLATION = "SANDBOX_VIOLATION"

ERROR_CODES = frozenset(
    (
        VALIDATION_ERROR,
        COUPLING_VIOLATION,
        ILL_CONDITIONED_FIT,
        CONFLICT_OR_EXISTS,
        READONLY_BUILTIN,
        SANDBOX_VIOLATION,
    )
)


class LoomCastError(Exception):
    """Structured error carrying a protocol error code, hint, and optional details."""

    def __init__(self, code: str, message: str, hint: str = "", details: dict | None = None):
        if code not in ERROR_CODES:
            raise ValueError(f"Unknown LoomCast error code: {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.details = details if details is not None else {}

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "details": self.details,
        }
