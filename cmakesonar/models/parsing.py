"""Define source spans, coordinates, and tokens used by the parser."""

from cmakesonar.common import typing

class Span:
    def __init__(
        self,
        start: int,
        end: int | None = None,
        *,
        inner_spans: list["Span"] | None = None,
    ):
        self.start = start
        self.end = end or start + 1
        self.inner_spans = (inner_spans or []).copy()

    @property
    def length(self):
        return self.end - self.start

    def __iter__(self):
        yield self.start
        yield self.end

    def with_inner_spans(self, *inner_spans: "Span"):
        return Span(self.start, self.end, inner_spans=list(inner_spans))


class Coords:
    def __init__(self, line: int, col: int):
        self.line = line
        self.col = col

    def __iter__(self):
        yield self.line
        yield self.col

TokenType = typing.Literal[
    "comment",
    "command_name",
    "lparen",
    "rparen",
    "double_quote",
    "quoted_literal",
    "dollar_lbrace",
    "braced_literal",
    "quoted_braced_literal",
    "rbrace",
    "unwrapped_literal",
    "argument_separator",
    "list_separator",
    "whitespace",
    "error",
    "keyword",
    "variable_name",
    "macro_name",
    "function_name",
    "generator_expr_end",
    "generator_expr_start",
    "generator_expr_literal",
    "generator_expr",
    "backslash"
]

class Token:
    def __init__(self, token_type: TokenType | None, value: str, pos: int):
        self.token_type: TokenType | None = token_type
        self.value = value
        self.pos = pos

    @property
    def span(self):
        return Span(self.pos, self.pos + len(self.value))

    def __repr__(self):
        type_name = self.token_type or "Token"
        return f"{type_name}({repr(self.value)})"
