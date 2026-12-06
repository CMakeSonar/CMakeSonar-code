"""Parse CMake source files into commands, expressions, and tokens."""

from cmakesonar.models import *
from . import utils
import re
import os

def parse_cmake(src: str, *, issues: dict[str, list[Issue]], path: str | None):
    parser = _CMakeParser(src, path)
    comp_unit = parser.parse_comp_unit()
    for path, _issues in parser.issues.items():
        if path not in issues:
            issues[path] = []
        issues[path] += _issues
    return (comp_unit, parser.tokens)


class _CMakeParser:
    def __init__(self, src: str, path: str | None = None):
        assert "\r" not in src, "Source code should be normalized"
        self.src = src
        self.pos = 0
        self.tokens: dict[str, list[Token]] = {}
        self.issues: dict[str, list[Issue]] = {}
        self.path: str = path or "default"

    def emit_issue(self, issue: Issue):
        if self.path not in self.issues:
            self.issues[self.path] = []
        self.issues[self.path].append(issue)

    def emit_warning(
        self,
        message: str = "",
        /,
        *,
        span: Span | None = None,
        inner_warning: CMakeWarning | None = None,
    ):
        span = span or Span(self.pos, self.pos + 1)
        self.emit_issue(CMakeWarning(message, span, inner_warning=inner_warning))

    def syntax_error(
        self,
        message: str = "",
        /,
        *,
        span: Span | None = None,
        pos: int | None = None,
        inner_error: CMakeError | None = None,
    ):
        pos = pos or self.pos
        span = span or Span(pos, pos + 1)
        return CMakeSyntaxError(message, span, inner_error=inner_error)

    def emit_syntax_error(
        self,
        message: str = "",
        /,
        *,
        span: Span | None = None,
        pos: int | None = None,
        inner_error: CMakeError | None = None,
    ):
        self.emit_issue(
            self.syntax_error(message, span=span, pos=pos, inner_error=inner_error)
        )

    def consume_regex(
        self,
        regex: str,
        /,
        name: str | None = None,
        *,
        token_type: TokenType | None = None,
        flags: int = 0,
    ):
        match = re.match(regex, self.src[self.pos :], flags)
        if match:
            value = match.group(0)
            if self.path not in self.tokens:
                self.tokens[self.path] = []
            if (
                self.tokens[self.path]
                and self.tokens[self.path][-1].span.end > self.pos
            ):
                self.tokens[self.path][-1].value = self.tokens[self.path][-1].value[
                    : -(self.tokens[self.path][-1].span.end - self.pos)
                ]
            token = Token(token_type, value, self.pos)
            self.tokens[self.path].append(token)
            self.pos += match.end()
            return token
        else:
            raise self.syntax_error(f"Expected {name or repr(regex)}")

    def peek_regex(self, regex: str, /, *, flags: int = 0):
        match = re.match(regex, self.src[self.pos :], flags)
        return match is not None

    def consume(
        self,
        string: str,
        /,
        name: str | None = None,
        *,
        token_type: TokenType | None = None,
    ):
        return self.consume_regex(
            re.escape(string), name or repr(string), token_type=token_type
        )

    def peek(self, *strings: str):
        return self.peek_regex(r"|".join(rf"{re.escape(s)}" for s in strings))

    def skip_until_regex(self, regex: str, /):
        self.consume_regex(rf"(.|\n)*?(?={regex}|$)", token_type="error")

    def skip_until(self, *strings: str) -> None:
        self.skip_until_regex(r"|".join(rf"{re.escape(s)}" for s in strings))

    def rollback_to(self, pos: int, *, rollback_issues: bool = True):
        assert (
            pos <= self.pos
        ), "Cannot rollback to a position after the current position"
        self.pos = pos
        if self.path not in self.tokens:
            self.tokens[self.path] = []
        self.tokens[self.path] = [
            t for t in self.tokens[self.path] if t.span.start < pos
        ]
        if rollback_issues:
            if self.path not in self.issues:
                self.issues[self.path] = []
            self.issues[self.path] = [
                i for i in self.issues[self.path] if i.span.start < pos
            ]

    def parse_comp_unit(self):
        commands: list[Command] = []
        while True:
            self.parse_optional_whitespace(multiline=True)
            if self.peek_regex(r"$"):
                break
            if self.peek("#"):
                self.parse_comment()
            else:
                try:
                    cmd = self.parse_command(index=len(commands))
                    commands.append(cmd)
                    if cmd.name == "add_subdirectory" and self.path != "default":
                        for arg in cmd.args:
                            if isinstance(arg.expr, LiteralValue):
                                subdir = arg.expr.value
                                path = os.path.join(self.path, subdir)
                                src_path = os.path.join(path, "CMakeLists.txt")
                                if not os.path.exists(src_path):
                                    self.emit_warning(
                                        f"File {src_path} does not exist.",
                                        span=arg.span,
                                    )
                                    continue
                                with open(src_path, "r", encoding="utf-8") as f:
                                    src = f.read()
                                src = utils.normalize_cmake_code(src)
                                issues: dict[str, list[Issue]] = {}
                                comp_unit, tokens = parse_cmake(
                                    src, issues=issues, path=path
                                )
                                for path, tokens in tokens.items():
                                    if path not in self.tokens:
                                        self.tokens[path] = []
                                    self.tokens[path] += tokens
                                for path, _issues in issues.items():
                                    if path not in self.issues:
                                        self.issues[path] = []
                                    self.issues[path] += _issues
                                commands += comp_unit.commands
                except CMakeError as err:
                    self.emit_issue(err)
                    self.skip_until_regex(r"[a-zA-Z_][a-zA-Z0-9_]*\s*\(|#")
        return CompUnit(commands)

    def parse_command(self, *, index: int):
        start_pos = self.pos

        name = self.parse_command_name()
        name_end_pos = self.pos

        if not self.peek_regex(r"\s*\("):
            raise self.syntax_error("Expected '('")

        self.parse_optional_whitespace(multiline=True)

        lparen_pos = self.pos
        self.consume("(", token_type="lparen")

        args: list[Argument] = []
        args_start_pos = lparen_pos + 1
        args_end_pos = args_start_pos

        self.parse_optional_whitespace(multiline=True)

        arg = None
        if not self.peek(")"):
            while True:
                if self.peek("#"):
                    self.parse_comment()
                    self.parse_newline()
                    self.parse_optional_whitespace(multiline=True)
                    continue
                else:
                    if self.peek("\\"): 
                        self.pos += 1
                    if self.path not in self.tokens:
                        self.tokens[self.path] = []
                    if (
                        self.tokens
                        and self.tokens[self.path][-1].token_type
                        not in (";", "whitespace")
                        and args
                        and not self.peek_regex(r"[\s;\)]")
                    ):
                        self.emit_warning(
                            "Argument not separated from preceding argument by whitespace"
                        )

                    if self.peek(";"):
                        if not args:
                            self.emit_warning("Empty argument", span=Span(self.pos))
                        self.consume(r";", token_type="argument_separator")
                        self.parse_optional_whitespace(multiline=True)
                        if self.peek(")"):
                            self.emit_warning("Empty argument")

                    if self.peek(")"):
                        break
                    elif self.peek(";"):
                        self.emit_warning("Empty argument", span=Span(self.pos))
                        continue
                    elif self.peek_regex(
                        r"\(|$"
                    ):
                        if self.peek("(") and (
                            last_command_name_matches := list(
                                re.finditer(
                                    r"[a-zA-Z_][a-zA-Z0-9_]*\s*$", self.src[: self.pos]
                                )
                            )
                        ):

                            self.rollback_to(
                                max(0, last_command_name_matches[0].start())
                            )

                            while args:
                                if args[-1].span.end <= self.pos:
                                    break
                                args.pop()

                        if args:
                            err_end_pos = args[-1].span.end
                        else:
                            err_end_pos = lparen_pos + 1
                        self.emit_syntax_error(
                            f"Missing closing parenthesis ')' for '{name}' command",
                            span=Span(lparen_pos, err_end_pos).with_inner_spans(
                                Span(err_end_pos)
                            ),
                        )
                        break
                    else:
                        arg = self.parse_argument(index=len(args) + 1)
                        args.append(arg)

                        if not args:
                            args_start_pos = arg.span.start
                        args_end_pos = arg.span.end

                        self.parse_optional_whitespace(multiline=True)

        if self.peek(")"):
            rparen_pos = self.pos
            self.consume(")", token_type="rparen")

            end_pos = self.pos

            self.parse_optional_whitespace(multiline=False)
            if self.peek("#"):
                self.parse_comment()
            elif self.peek_regex(r"$"):
                pass
            elif self.peek("\n"):
                self.parse_newline()
            else:
                self.emit_syntax_error("Expected comment, newline, or EOF")
                self.skip_until_regex(r"\s*#|\n")
        else:
            rparen_pos = args_end_pos
            end_pos = self.pos

        return Command(
            name,
            args,
            index=index,
            span=Span(start_pos, end_pos),
            name_span=Span(start_pos, name_end_pos),
            lparen_pos=lparen_pos,
            rparen_pos=rparen_pos,
            args_span=Span(args_start_pos, args_end_pos),
            dir=self.path,
        )

    def parse_comment(self):
        return self.consume_regex(r"#.*", token_type="comment")

    def parse_optional_whitespace(self, *, multiline: bool):
        return (
            self.consume_regex(
                r"\s+|$" if multiline else r"[ \t]+|$",
                "whitespace",
                token_type="whitespace",
            )
            if (self.peek_regex(r"\s|$" if multiline else r"[ \t]|$"))
            else None
        )

    def parse_backslash(self):
        return self.consume("\\", "backslash", token_type="backslash")

    def parse_newline(self):
        return self.consume("\n", "newline", token_type="whitespace")

    def parse_command_name(self):
        return self.consume_regex(
            r"[a-zA-Z_][a-zA-Z0-9_]*", "command name", token_type="command_name"
        ).value.lower()

    def parse_argument(self, index: int):
        start_pos = self.pos

        quoted = False
        if self.peek('"'):
            quoted = True
            self.consume('"', token_type="double_quote")
            if self.peek('"'):
                expr = LiteralValue("")
            else:
                try:
                    expr = self.parse_expression(wrapper="double_quotes")
                except CMakeError as err:
                    self.emit_issue(err)
                    expr = ErrorExpression(span=Span(start_pos, self.pos))
            self.consume(
                '"', "closing quote '\"'", token_type="double_quote"
            )
        else:
            quoted = False
            try:
                expr = self.parse_expression()
            except CMakeError as err:
                self.emit_issue(err)
                expr = ErrorExpression(span=Span(start_pos, self.pos))

        end_pos = self.pos

        return Argument(expr, index=index, span=Span(start_pos, end_pos), quoted=quoted)

    def get_literal_token_type(
        self,
        wrapper: typing.Literal[
            "double_quotes", "double_quotes_dollar_braces", "dollar_braces", "generator_expr","none"
        ],
    ) -> TokenType:
        match wrapper:
            case "double_quotes":
                return "quoted_literal"
            case "double_quotes_dollar_braces":
                return "quoted_braced_literal"
            case "dollar_braces":
                return "braced_literal"
            case "generator_expr":
                return "generator_expr_literal"
            case "none":
                return "unwrapped_literal"

    def parse_expression(
        self,
        *,
        wrapper: typing.Literal[
            "double_quotes", "double_quotes_dollar_braces", "dollar_braces", "generator_expr","none"
        ] = "none",
    ) -> Expression:
        start_pos = self.pos

        result_elems: list[Expression] = []
        current_elem = None
        is_list = False
        while True:
            literal_value = None

            if self.peek("${"):
                try_start_pos = self.pos
                try:
                    var_expansion = self.parse_variable_expansion(wrapper=wrapper)
                    if current_elem is None:
                        current_elem = var_expansion
                    else:
                        current_elem = StringConcat([current_elem, var_expansion])
                except CMakeError as err:
                    if self.peek("}"):
                        self.consume("}", token_type="rbrace")
                        self.emit_syntax_error(
                            "Empty variable expansion syntax",
                            span=Span(try_start_pos, self.pos),
                        )
                    else:
                        self.emit_syntax_error(
                            "Incomplete variable expansion syntax",
                            span=Span(
                                try_start_pos,
                                self.pos + 1,
                                inner_spans=[Span(self.pos)],
                            ),
                            inner_error=err,
                        )
                    current_elem = ErrorExpression(span=Span(try_start_pos, self.pos))
            elif self.peek("$<BUILD_INTERFACE:") or self.peek("$<INSTALL_INTERFACE:"):
                try_start_pos = self.pos
                try:
                    generator_expr = self.parse_generator_expression(wrapper=wrapper)
                    if current_elem is None:
                        current_elem = generator_expr
                    else:
                        current_elem = StringConcat([current_elem, generator_expr])
                except CMakeError as err:
                    self.emit_syntax_error(
                        "Incomplete generator expression syntax",
                        span=Span(
                            try_start_pos,
                            self.pos + 1,
                            inner_spans=[Span(self.pos)],
                        ),
                        inner_error=err,
                    )
                    current_elem = ErrorExpression(span=Span(try_start_pos, self.pos))

            elif wrapper == "double_quotes" and self.peek(";"):
                is_list = True
                if current_elem is None:
                    result_elems.append(LiteralValue(""))
                else:
                    result_elems.append(current_elem)
                    current_elem = None
                self.consume(";", token_type="list_separator")

            else:
                match wrapper:
                    case "double_quotes":
                        literal_peek = self.peek_regex(
                            r"\\(.|\n)|[^;\\\"]"
                        ) or self.peek(";")
                    case "double_quotes_dollar_braces":
                        literal_peek = self.peek_regex(r"\\(.|\n)|[^;\\\"\}]")
                    case "dollar_braces":
                        literal_peek = self.peek_regex(r"[^\s;\}\"\(\)]")
                    case "generator_expr":
                        literal_peek = self.peek_regex(r"[^>][^>\$]*")
                    case "none":
                        literal_peek = self.peek_regex(r"[^\s;\"\(\)]")

                if literal_peek:
                    literal_value = self.parse_literal_value(wrapper=wrapper)

                else:
                    if current_elem is None:
                        result_elems.append(LiteralValue(""))
                    else:
                        result_elems.append(current_elem)

                    if is_list:
                        return ListConcat(
                            result_elems,
                            span=Span(start_pos, self.pos),
                            omit_empty_operands=False,
                        )
                    elif not result_elems:
                        raise self.syntax_error("Expected expression")
                    else:
                        assert len(result_elems) == 1
                        return result_elems[0]

            if literal_value:
                if current_elem is None:
                    current_elem = literal_value
                elif isinstance(current_elem, LiteralValue):
                    value = current_elem.value + literal_value.value
                    self.rollback_to(
                        typing.cast(Span, current_elem.span).start,
                        rollback_issues=False,
                    )
                    token = self.consume(
                        value, token_type=self.get_literal_token_type(wrapper)
                    )
                    current_elem = LiteralValue(value, token=token)
                else:
                    current_elem = StringConcat([current_elem, literal_value])

    def parse_generator_expression(
        self,
        *,
        wrapper: typing.Literal[
            "double_quotes", "double_quotes_dollar_braces", "dollar_braces", "generator_expr","none"
        ],
    ):
        start_pos = self.pos

        if self.peek("$<BUILD_INTERFACE:"):
            self.consume("$<BUILD_INTERFACE:", token_type="generator_expr_start")
        elif self.peek("$<INSTALL_INTERFACE:"):
            self.consume("$<INSTALL_INTERFACE:", token_type="generator_expr_start")
        else:
            raise self.syntax_error("Expected generator expression")

        expr = self.parse_expression(
            wrapper=(
                "double_quotes_dollar_braces"
                if wrapper in ("double_quotes", "double_quotes_dollar_braces")
                else "generator_expr"
            )
        )

        self.consume(">", "closing '>'", token_type="generator_expr_end")

        return expr

    def parse_variable_expansion(
        self,
        *,
        wrapper: typing.Literal[
            "double_quotes", "double_quotes_dollar_braces", "dollar_braces", "generator_expr","none"
        ],
    ):
        start_pos = self.pos
        self.consume("${", token_type="dollar_lbrace")
        expr = self.parse_expression(
            wrapper=(
                "double_quotes_dollar_braces"
                if wrapper in ("double_quotes", "double_quotes_dollar_braces")
                else "dollar_braces"
            )
        )
        if expr.has_literal_value(""):
            raise self.syntax_error("Empty variable name")
        self.consume("}", "closing brace '}'", token_type="rbrace")
        return VarExpansion(expr, span=Span(start_pos, self.pos))

    def parse_literal_value(
        self,
        *,
        wrapper: typing.Literal[
            "double_quotes", "double_quotes_dollar_braces", "dollar_braces", "none", "generator_expr"
        ] = "none",
    ):
        def handle_escape_sequences(token: Token, escape_chars: str):
            result = ""
            for unit_match in re.finditer(r"\\(?P<escape_char>.|\n)|.|\n", token.value):
                if escape_char := unit_match.group("escape_char"):
                    assert isinstance(escape_char, str)
                    if escape_char in escape_chars:
                        match escape_char:
                            case "\n":
                                replace_char = ""
                            case _:
                                replace_char = escape_char
                    else:
                        replace_char = None
                    if replace_char is None:
                        replace_char = "\\" + escape_char
                        self.emit_warning(
                            f"Invalid escape sequence '\\{escape_char}'",
                            span=Span(
                                token.span.start + unit_match.start(),
                                token.span.start + unit_match.end(),
                            ),
                        )
                    result += replace_char
                else:
                    unit = unit_match.group(0)
                    result += unit
            return result

        token_type = self.get_literal_token_type(wrapper)

        match wrapper:
            case "double_quotes":
                token = self.consume_regex(
                    r"(\\(.|\n)|[^;\\\"])(\\(.|\n)|[^;\\\"\$])*", token_type=token_type
                )
                value = handle_escape_sequences(token, '\\";\n$tn')
                return LiteralValue(value, token=token)
            case "double_quotes_dollar_braces":
                token = self.consume_regex(
                    r"(\\(.|\n)|[^;\\\"\}])(\\(.|\n)|[^;\\\"\}\$])*",
                    token_type=token_type,
                )
                value = handle_escape_sequences(token, '\\"};\n$tn')
                return LiteralValue(value, token=token)
            case "dollar_braces":
                token = self.consume_regex(
                    r"[^\s;\}\"\(\)][^\s;\}\"\(\)\$]*", token_type=token_type
                )
                value = token.value
                return LiteralValue(value, token=token)
            case "generator_expr":
                token = self.consume_regex(
                    r"[^>][^>\$]*", token_type=token_type
                )
                value = token.value
                return LiteralValue(value, token=token)
            case "none":
                token = self.consume_regex(
                    r"[^\s;\"\(\)][^\s;\"\(\)\$]*", token_type=token_type
                )
                value = token.value
                return LiteralValue(value, token=token)
