"""Normalize source text and convert offsets to line and column positions."""

from cmakesonar.models import *

def normalize_cmake_code(code: str):
    code = code.replace("\r\n", "\n").replace(
        "\r", "\n"
    )
    code = code.replace("\t", " ")
    return code


def get_position_coordinates(text: str, pos: int):
    line_num = text.count("\n", 0, pos) + 1
    col_num = pos - text.rfind("\n", 0, pos)
    return Coords(line_num, col_num)


def get_span_coordinates(text: str, span: Span):
    return (
        get_position_coordinates(text, span.start),
        get_position_coordinates(text, span.end),
    )


def get_line_by_position(text: str, pos: int):
    line_num = get_position_coordinates(text, pos).line
    return text.split("\n")[line_num - 1]


def get_lines_by_span(text: str, span: Span):
    start_line_num, end_line_num = tuple(
        c.line for c in get_span_coordinates(text, span)
    )
    return text.split("\n")[start_line_num - 1 : end_line_num]


def cut_span_within_range(span_to_cut: Span, range: Span):
    return Span(max(range.start, span_to_cut.start), min(range.end, span_to_cut.end))


def get_token_value_within_range(token: Token, range: Span):
    part_span = Span(max(range.start, token.span.start), min(range.end, token.span.end))
    part_value = token.value[
        part_span.start - token.span.start : part_span.end - token.span.start
    ]
    return part_value
