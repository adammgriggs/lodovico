"""Plain-language errors.

Every error that can reach a person is a :class:`LodovicoError`. It carries a
short message saying what went wrong, an optional hint saying what to try, and
an exit code for the command line. Technical detail goes to the log, never to
the message.
"""

from __future__ import annotations


class ExitCode:
    OK = 0
    UNEXPECTED = 1
    USAGE = 2
    BAD_INPUT = 3          # a file or value was rejected
    PROJECT_PROBLEM = 4    # project missing, damaged beyond repair, or invalid
    BUSY = 5               # another program is using the project
    PARTIAL = 6            # some of the work succeeded, some did not
    STORAGE = 7            # disk full, no permission, read-only folder
    LIMIT = 8              # a time or memory limit stopped the work
    INTERRUPTED = 130


class LodovicoError(Exception):
    """An error with a message meant for people."""

    exit_code = ExitCode.UNEXPECTED

    def __init__(self, message: str, hint: str | None = None, *, detail: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        #: Technical detail for the log only.
        self.detail = detail

    def user_text(self) -> str:
        return self.message if not self.hint else f"{self.message}\n{self.hint}"

    def to_dict(self) -> dict:
        return {"error": type(self).__name__, "message": self.message, "hint": self.hint,
                "exit_code": self.exit_code}


class UsageError(LodovicoError):
    exit_code = ExitCode.USAGE


class InputRejected(LodovicoError):
    """A file or value was refused (wrong type, too big, damaged...)."""

    exit_code = ExitCode.BAD_INPUT


class UnsupportedFile(InputRejected):
    pass


class DamagedFile(InputRejected):
    pass


class TooLarge(InputRejected):
    pass


class NewerFormat(UnsupportedFile):
    """A file written by a newer Lodovico than this one."""


class ChecksumMismatch(DamagedFile):
    """Files in a project file do not match the checksums recorded for them."""

    def __init__(self, message: str, hint: str | None = None, *, detail: str | None = None,
                 mismatches: list | None = None):
        super().__init__(message, hint, detail=detail)
        self.mismatches = mismatches or []

    def to_dict(self) -> dict:
        return {**super().to_dict(), "mismatches": self.mismatches[:50]}


class EncryptedPDF(InputRejected):
    pass


class ProjectExists(UsageError):
    """The place a project should be opened into is taken. Never overwritten; carries a free name."""

    def __init__(self, message: str, hint: str | None = None, *, suggestion: str | None = None):
        super().__init__(message, hint)
        self.suggestion = suggestion

    def to_dict(self) -> dict:
        return {**super().to_dict(), "suggestion": self.suggestion}


class BadPageSelection(UsageError):
    pass


class BadRegion(UsageError):
    pass


class ProjectError(LodovicoError):
    exit_code = ExitCode.PROJECT_PROBLEM


class ProjectNotFound(ProjectError):
    pass


class ProjectDamaged(ProjectError):
    pass


class ProjectBusy(LodovicoError):
    exit_code = ExitCode.BUSY


class StorageError(LodovicoError):
    exit_code = ExitCode.STORAGE


class LimitExceeded(LodovicoError):
    exit_code = ExitCode.LIMIT


class WorkerCrashed(InputRejected):
    """The helper process decoding a file died (for example a crash in a library)."""


class PartialSuccess(LodovicoError):
    exit_code = ExitCode.PARTIAL

    def __init__(self, message: str, hint: str | None = None, *, result=None, detail=None):
        super().__init__(message, hint, detail=detail)
        self.result = result


def storage_error_from_oserror(exc: OSError, what: str) -> StorageError:
    """Translate an OSError raised while writing into a plain message."""
    import errno

    code = getattr(exc, "errno", None)
    if code in (errno.ENOSPC, getattr(errno, "EDQUOT", -1), errno.EFBIG):
        return StorageError(f"There is not enough disk space to {what}.",
                            "Free some space on the disk and try again. Nothing was changed.",
                            detail=repr(exc))
    if code in (errno.EACCES, errno.EPERM, errno.EROFS):
        return StorageError(f"Lodovico is not allowed to write here, so it could not {what}.",
                            "Check that the folder is not read-only and that you have permission to change it.",
                            detail=repr(exc))
    if code == errno.ENAMETOOLONG:
        return StorageError(f"A file name or path is too long, so Lodovico could not {what}.",
                            "Use a shorter folder path or project name.", detail=repr(exc))
    return StorageError(f"A disk problem stopped Lodovico from being able to {what}.",
                        "Check the disk and try again. Nothing was changed.", detail=repr(exc))
