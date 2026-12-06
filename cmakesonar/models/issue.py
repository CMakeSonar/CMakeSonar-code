"""Define the diagnostic types reported during CMake analysis."""

from .parsing import *
from .semantics import *
from cmakesonar.common import typing
from abc import ABC as AbstractBaseClass, abstractmethod

IssueType = typing.Literal["error", "warning"]

class Issue(AbstractBaseClass):
    def __init__(
        self,
        display_name: str,
        issue_type: IssueType,
        message: str,
        span: Span,
        inner_issue: "Issue | None",
    ):
        self.display_name = display_name
        self.issue_type: IssueType = issue_type
        self._message = message
        self.span = span
        self.inner_issue = inner_issue

        match issue_type:
            case "error":
                self.level = 3
            case "warning":
                self.level = 2
            case _:
                assert False

    @property
    def message(self):
        return self._message + (
            "; " + self.inner_issue.message
            if self.inner_issue and self.inner_issue.message
            else ""
        )


class CMakeError(Issue, Exception):
    def __init__(
        self,
        message: str,
        span: Span,
        *,
        display_name: str = "Error",
        inner_error: "CMakeError | None" = None,
    ):
        Issue.__init__(self, display_name, "error", message, span, inner_error)
        Exception.__init__(self, message)


class CMakeSyntaxError(CMakeError):
    def __init__(
        self, message: str, span: Span, *, inner_error: "CMakeError | None" = None
    ):
        super().__init__(
            message, span, display_name="Syntax Error", inner_error=inner_error
        )


class CMakeStructureError(CMakeError):
    def __init__(
        self, message: str, span: Span, *, inner_error: "CMakeError | None" = None
    ):
        super().__init__(
            message, span, display_name="Structure Error", inner_error=inner_error
        )


class CMakeArgumentError(CMakeError):
    def __init__(
        self, message: str, span: Span, *, inner_error: "CMakeError | None" = None
    ):
        super().__init__(
            message, span, display_name="Argument Error", inner_error=inner_error
        )


class CMakeTypeError(CMakeError):
    def __init__(
        self,
        message: str,
        span: Span,
        *,
        inner_error: "CMakeError | None" = None,
    ):
        super().__init__(
            message, span, display_name="Type Error", inner_error=inner_error
        )


class CMakeWarning(Issue, Warning):
    def __init__(
        self,
        message: str,
        span: Span,
        *,
        display_name: str = "Warning",
        inner_warning: "CMakeWarning | None" = None,
    ):
        super().__init__(
            display_name,
            "warning",
            message,
            span,
            inner_warning,
        )
