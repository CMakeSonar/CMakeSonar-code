"""Render CMake source excerpts and diagnostics with ANSI styling."""

from .rich_io_utils import *
from .text_utils import *
from cmakesonar.models import *
import os

TAB_SIZE = 4

emit_warning = False

printed_map : dict[str, bool] = {}

ONLY_TYPE_ERROR : bool = True

def _render_indentation(indent_str: str):
    return styled(
        re.sub(
            r"^(?P<tab>(" + " " * TAB_SIZE + r")*)(?P<rem>( )*)",
            lambda m: m.group("tab").replace(" " * TAB_SIZE, "│" + " " * (TAB_SIZE - 1))
            + m.group("rem")[:1].replace(" ", "│")
            + m.group("rem")[1:],
            indent_str,
        ),
        "dark_grey",
        "dim",
    )


def render_cmake_snippet(src: str, tokens: list[Token], range: Span):
    result = ""

    for token in tokens:
        if token.span.end <= range.start:
            continue
        if token.span.start >= range.end:
            break

        part_span = cut_span_within_range(token.span, range)
        part_value = get_token_value_within_range(token, part_span)
        part_start_coords, part_end_coords = get_span_coordinates(src, part_span)

        if token.token_type == "keyword":
            result += styled(part_value, "bright_blue", "bold")
        elif token.token_type == "variable_name":
            result += styled(part_value, "white", "italic")
        elif token.token_type in ("macro_name", "function_name"):
            result += styled(part_value, "bright_blue", "bold")
        elif token.token_type == "comment":
            result += styled(part_value, "green", "dim", "italic")
        elif token.token_type == "command_name":
            result += styled(part_value, "bright_blue", "bold")
        elif token.token_type in ("lparen", "rparen"):
            result += styled(part_value, "blue")
        elif token.token_type == "double_quote":
            result += styled(part_value, "dim")
        elif token.token_type == "quoted_literal":
            for unit_match in re.finditer(r"\\(.|\n|$)|[^\\]*", part_value):
                unit = unit_match.group(0)
                for char in unit:
                    style_attrs: list[StyleAttribute] = (
                        ["bright_cyan", "bold"] if unit.startswith("\\") else ["cyan"]
                    )
                    if char == " ":
                        char = "␣"
                        style_attrs += list[StyleAttribute](["dim"])
                    elif char == "\n" and unit != "\\\n":
                        char = "↵\n"
                        style_attrs += list[StyleAttribute](["dim"])
                    result += styled(char, *style_attrs)
        elif token.token_type == "dollar_lbrace":
            result += styled("$", "bright_magenta")
            result += styled("{", "bright_magenta")
        elif token.token_type in ("braced_literal", "quoted_braced_literal"):
            result += styled(part_value, "white", "italic")
        elif token.token_type == "rbrace":
            result += styled("}", "bright_magenta")
        elif token.token_type == "unwrapped_literal":
            result += styled(part_value, "cyan")
        elif token.token_type == "whitespace":
            lines = part_value.split("\n")
            result += "\n".join(
                (l if part_start_coords.col != 1 and i == 0 else _render_indentation(l))
                for i, l in enumerate(lines)
            )
        elif token.token_type == "argument_separator":
            result += styled(part_value, "dim")
        elif token.token_type == "list_separator":
            result += styled(part_value, "bright_magenta")
        elif token.token_type == "generator_expr_start":
            result += styled(part_value, "bright_magenta")
        elif token.token_type == "generator_expr_literal":
            result += styled(part_value, "bright_magenta")
        elif token.token_type == "generator_expr_end":
            result += styled(part_value, "bright_magenta")
        elif token.token_type == "error":
            result += styled(part_value, "red", "dim")
        else:
            assert False, f"Unhandled token type: {token.token_type}"

    return result


def get_color_for_issue_type(issue_type: IssueType, /) -> StyleAttribute:
    match issue_type:
        case "error":
            return "red"
        case "warning":
            return "yellow"


def get_color_for_issue(issue: Issue, /):
    return get_color_for_issue_type(issue.issue_type)


def print_cmake_snippet(
    _tokens: dict[str, list[Token]],
    span: Span,
    *,
    header: str,
    leading_blank_lines: int = 0,
    line_padding: int | None = None,
    trim_indentation: bool = False,
    _issues: dict[str, list[Issue]] | None = None,
    inline_issue_messages: bool = False,
):
    if "default" in _tokens.keys():
        _tokens[header] = _tokens.pop("default")

    if _issues:
        if"default" in _issues.keys():
            _issues[header] = _issues.pop("default") if _issues else []

    for _header, tokens in _tokens.items():
        if "." not in _header:
            _header = os.path.join(_header, "CMakeLists.txt")
        with open(_header, "r", encoding="utf-8") as f:
            src = f.read()
        src = normalize_cmake_code(src)
        span_coords = get_span_coordinates(src, span)
        start_line_num, start_col_num = span_coords[0]
        end_line_num, end_col_num = span_coords[1]

        lines = get_lines_by_span(src, span)
        if trim_indentation:
            trimmed_indentation = min(len(l) - len(l.lstrip()) for l in lines)
            lines = [l[trimmed_indentation:] for l in lines]
        else:
            trimmed_indentation = 0

        line_padding = line_padding or 1

        first_line_start_pos = max(
            0, src.rfind("\n", 0, span.start) + 1
        )
        max_line_num_width = len(str(end_line_num))

        if _header:
            print_styled("".rjust(max_line_num_width + 1) + " →", "dark_grey", end=" ")
            print(_header)

        for _ in range(leading_blank_lines):
            print_styled("".rjust(max_line_num_width + 1) + " │", "dark_grey")

        issues = _issues.get(src, []) if _issues else None

        issues = sorted(
            issues or [], key=lambda co: co.span.start
        )

        issue_iterator = 0
        token_iterator = 0
        for line_iterator, line in enumerate(lines):
            line_num = start_line_num + line_iterator
            line_start_pos = (
                first_line_start_pos
                + sum(trimmed_indentation + len(l + "\n") for l in lines[:line_iterator])
                + trimmed_indentation
            )
            line_end_pos = line_start_pos + len(line)

            line_tokens: list[Token] = []
            token_iterator = max(
                0, token_iterator - 1
            )
            while (
                token_iterator < len(tokens)
                and tokens[token_iterator].span.end <= line_start_pos
            ):
                token_iterator += 1
            while (
                token_iterator < len(tokens)
                and tokens[token_iterator].span.start
                <= line_end_pos
            ):
                line_tokens.append(tokens[token_iterator])
                token_iterator += 1

            print_styled(
                str(line_num).rjust(max_line_num_width + 1) + " │", "dark_grey", end=""
            )
            print(" " * line_padding, end="")
            print(
                render_cmake_snippet(src, tokens, Span(line_start_pos, line_end_pos + 1)),
                end="",
            )
            if line_end_pos == len(src):
                print()

            while (
                issue_iterator < len(issues) - 1
                and issues[issue_iterator].span.end <= line_start_pos
            ):
                issue_iterator += 1
            k = issue_iterator

            while (
                k < len(issues)
                and (mark_span := (issue := issues[k]).span).start
                <= line_end_pos
            ):
                color = get_color_for_issue(issue)

                line_mark_start = max(mark_span.start, line_start_pos)
                line_mark_end = min(mark_span.end, line_end_pos)

                line_emphasis_spans: list[Span] = []
                if mark_span.inner_spans:
                    emphasis_spans = sorted(
                        mark_span.inner_spans, key=lambda s: s.start
                    )
                    for inner_span in emphasis_spans:
                        line_emphasis_span = Span(
                            max(inner_span.start, line_start_pos),
                            min(inner_span.end, line_end_pos),
                        )
                        if line_emphasis_span.length >= 0:
                            line_emphasis_spans.append(line_emphasis_span)
                else:
                    line_emphasis_spans.append(Span(line_mark_start, line_mark_end))

                if line_mark_start <= line_mark_end:
                    mark_start_col, mark_end_col = (
                        line_mark_start - line_start_pos,
                        line_mark_end - line_start_pos,
                    )
                    if line_mark_start == line_end_pos:
                        mark_end_col += 1

                    print_styled(
                        "".rjust(max_line_num_width + 1) + " │", "dark_grey", end=""
                    )
                    print_styled(" " * line_padding, end="")

                    leading_whitespace_length = 0
                    if line_tokens and line_tokens[0].token_type == "whitespace":
                        leading_whitespace_length = len(
                            get_token_value_within_range(
                                line_tokens[0], Span(line_start_pos, line_end_pos)
                            )
                        )
                        print_styled(
                            _render_indentation(
                                " " * min(mark_start_col, leading_whitespace_length)
                            ),
                            end="",
                        )
                    print_styled(" " * (mark_start_col - leading_whitespace_length), end="")
                    last_em_end_col = mark_start_col
                    for emphasis_start, emphasis_end in line_emphasis_spans:
                        if emphasis_start == line_end_pos:
                            emphasis_end += (
                                1
                            )
                        emphasis_start_col, emphasis_end_col = (
                            emphasis_start - line_start_pos,
                            emphasis_end - line_start_pos,
                        )
                        print_styled(
                            "~" * (emphasis_start_col - last_em_end_col),
                            color,
                            "dim",
                            end="",
                        )
                        print_styled(
                            "^"
                            * (emphasis_end_col - max(last_em_end_col, emphasis_start_col)),
                            color,
                            "bold",
                            end="",
                        )
                        last_em_end_col = max(last_em_end_col, emphasis_end_col)
                    print_styled(
                        "~" * (mark_end_col - last_em_end_col), color, "dim", end=""
                    )

                    if (
                        mark_span.end <= line_end_pos + 1 or line_iterator == len(lines) - 1
                    ):
                        if inline_issue_messages:
                            print(" ", end="")
                            print_styled(issue.message, color, end="")
                    print()
                k += 1
        print()


def print_issue(issue: Issue, /, *, path: str, src: str, tokens: dict[str,list[Token]]):
    color = get_color_for_issue(issue)

    span = issue.span
    while True:
        span_coords = get_span_coordinates(src, span)
        start_line_num, start_col_num = span_coords[0]
        end_line_num, end_col_num = span_coords[1]
        if end_col_num == 1:
            span.end -= 1
        else:
            break

    print_styled(issue.display_name + ":", color, "bold", end=" ")
    print_styled(issue.message, "bold")

    print_cmake_snippet(
        tokens,
        issue.span,
        header=path + ":" + str(start_line_num) + ":" + str(start_col_num),
        leading_blank_lines=1,
        line_padding=4,
        trim_indentation=True,
        _issues={path: [issue]},
    )


def print_cmake_snippet_with_issue(
    src: str,
    tokens: list[Token],
    span: Span,
    *,
    header: str | None = None,
    leading_blank_lines: int = 0,
    line_padding: int | None = None,
    trim_indentation: bool = False,
    issues: list[Issue] | None = None,
    inline_issue_messages: bool = False,
):
    span_coords = get_span_coordinates(src, span)
    start_line_num, start_col_num = span_coords[0]
    end_line_num, end_col_num = span_coords[1]

    lines = get_lines_by_span(src, span)
    if len(lines) > 1:
        pass
        return
    if trim_indentation:
        trimmed_indentation = min(len(l) - len(l.lstrip()) for l in lines)
        lines = [l[trimmed_indentation:] for l in lines]
    else:
        trimmed_indentation = 0

    line_padding = line_padding or 1

    first_line_start_pos = max(
        0, src.rfind("\n", 0, span.start) + 1
    )
    max_line_num_width = len(str(end_line_num))

    if header:
        print_styled("".rjust(max_line_num_width + 1) + " →", "dark_grey", end=" ")
        print(header)

    for _ in range(leading_blank_lines):
        print_styled("".rjust(max_line_num_width + 1) + " │", "dark_grey")

    issues = sorted(
        issues or [], key=lambda co: co.span.start
    )

    issue_iterator = 0
    token_iterator = 0
    for line_iterator, line in enumerate(lines):
        line_num = start_line_num + line_iterator
        line_start_pos = (
            first_line_start_pos
            + sum(trimmed_indentation + len(l + "\n") for l in lines[:line_iterator])
            + trimmed_indentation
        )
        line_end_pos = line_start_pos + len(line)

        line_tokens: list[Token] = []
        token_iterator = max(
            0, token_iterator - 1
        )
        while (
            token_iterator < len(tokens)
            and tokens[token_iterator].span.end <= line_start_pos
        ):
            token_iterator += 1
        while (
            token_iterator < len(tokens)
            and tokens[token_iterator].span.start
            <= line_end_pos
        ):
            line_tokens.append(tokens[token_iterator])
            token_iterator += 1

        print_styled(
            str(line_num).rjust(max_line_num_width + 1) + " │", "dark_grey", end=""
        )
        print(" " * line_padding, end="")
        print(
            render_cmake_snippet(src, tokens, Span(line_start_pos, line_end_pos + 1)),
            end="",
        )
        if line_end_pos == len(src):
            print()

        while (
            issue_iterator < len(issues) - 1
            and issues[issue_iterator].span.end <= line_start_pos
        ):
            issue_iterator += 1
        k = issue_iterator

        while (
            k < len(issues)
            and (mark_span := (issue := issues[k]).span).start
            <= line_end_pos
        ):
            color = get_color_for_issue(issue)

            line_mark_start = max(mark_span.start, line_start_pos)
            line_mark_end = min(mark_span.end, line_end_pos)

            line_emphasis_spans: list[Span] = []
            if mark_span.inner_spans:
                emphasis_spans = sorted(
                    mark_span.inner_spans, key=lambda s: s.start
                )
                for inner_span in emphasis_spans:
                    line_emphasis_span = Span(
                        max(inner_span.start, line_start_pos),
                        min(inner_span.end, line_end_pos),
                    )
                    if line_emphasis_span.length >= 0:
                        line_emphasis_spans.append(line_emphasis_span)
            else:
                line_emphasis_spans.append(Span(line_mark_start, line_mark_end))

            if line_mark_start <= line_mark_end:
                mark_start_col, mark_end_col = (
                    line_mark_start - line_start_pos,
                    line_mark_end - line_start_pos,
                )
                if line_mark_start == line_end_pos:
                    mark_end_col += 1

                print_styled(
                    "".rjust(max_line_num_width + 1) + " │", "dark_grey", end=""
                )
                print_styled(" " * line_padding, end="")

                leading_whitespace_length = 0
                if line_tokens and line_tokens[0].token_type == "whitespace":
                    leading_whitespace_length = len(
                        get_token_value_within_range(
                            line_tokens[0], Span(line_start_pos, line_end_pos)
                        )
                    )
                    print_styled(
                        _render_indentation(
                            " " * min(mark_start_col, leading_whitespace_length)
                        ),
                        end="",
                    )
                print_styled(" " * (mark_start_col - leading_whitespace_length), end="")
                last_em_end_col = mark_start_col
                for emphasis_start, emphasis_end in line_emphasis_spans:
                    if emphasis_start == line_end_pos:
                        emphasis_end += (
                            1
                        )
                    emphasis_start_col, emphasis_end_col = (
                        emphasis_start - line_start_pos,
                        emphasis_end - line_start_pos,
                    )
                    print_styled(
                        "~" * (emphasis_start_col - last_em_end_col),
                        color,
                        "dim",
                        end="",
                    )
                    print_styled(
                        "^"
                        * (emphasis_end_col - max(last_em_end_col, emphasis_start_col)),
                        color,
                        "bold",
                        end="",
                    )
                    last_em_end_col = max(last_em_end_col, emphasis_end_col)
                print_styled(
                    "~" * (mark_end_col - last_em_end_col), color, "dim", end=""
                )

                if (
                    mark_span.end <= line_end_pos + 1 or line_iterator == len(lines) - 1
                ):
                    if inline_issue_messages:
                        print(" ", end="")
                        print_styled(issue.message, color, end="")
                print()
            k += 1


def print_issues(_issues: dict[str,list[Issue]], *, path: str, src: str, tokens: dict[str,list[Token]]):
    error_count = warning_count = 0

    if "default" in _issues.keys():
        _issues[path] = _issues.pop("default") if _issues else []
        tokens[path] = tokens.pop("default") if tokens else []

    for _path, issues in _issues.items():
        original_path = _path
        if ".cmake" not in _path and ".txt" not in _path:
            _path = os.path.join(_path, "CMakeLists.txt")
        with open(_path, "r", encoding="utf-8") as f:
            src = f.read()
        src = normalize_cmake_code(src)
        for issue in issues:
            if ONLY_TYPE_ERROR and not isinstance(issue, CMakeTypeError):
                continue
            if isinstance(issue, CMakeError):
                error_count += 1
            elif isinstance(issue, CMakeWarning):
                warning_count += 1
                if not emit_warning:
                    continue

            color = get_color_for_issue(issue)

            span = issue.span
            while True:
                span_coords = get_span_coordinates(src, span)
                start_line_num, start_col_num = span_coords[0]
                end_line_num, end_col_num = span_coords[1]
                if end_col_num == 1:
                    span.end -= 1
                else:
                    break

            def extract_error(s):
                return s.rsplit(':', 1)[-1].strip()

            half_header = _path + ":" + str(start_line_num) + ":" + extract_error(issue.message)
            if half_header not in printed_map:
                print_styled(issue.display_name + ":", color, "bold", end=" ")
                print_styled(issue.message, "bold")

                printed_map[half_header] = True
                print_cmake_snippet_with_issue(
                    src,
                    tokens[original_path],
                    issue.span,
                    header=_path + ":" + str(start_line_num) + ":" + str(start_col_num),
                    leading_blank_lines=1,
                    line_padding=4,
                    trim_indentation=True,
                    issues=[issue],
                )
                print()
        if not ONLY_TYPE_ERROR:
            if error_count or warning_count:
                if error_count:
                    s = "s" if error_count > 1 else ""
                    print_styled(
                        f"{error_count} error{s}", get_color_for_issue_type("error"), end=""
                    )
                if warning_count:
                    if error_count:
                        print(" and ", end="")
                    s = "s" if warning_count > 1 else ""
                    print_styled(
                        f"{warning_count} warning{s}",
                        get_color_for_issue_type("warning"),
                        end="",
                    )
                print(" emitted.")