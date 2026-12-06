"""Define CMake commands, expressions, and abstract syntax tree nodes."""

from .parsing import *
from cmakesonar.common import typing
from abc import ABC as AbstractBaseClass, abstractmethod
import re

class CompUnit:
    def __init__(self, commands: list["Command"]):
        self.commands = commands.copy()

    def __str__(self):
        return "\n".join(str(c) for c in self.commands)

    def __repr__(self):
        commands_str = (
            "[\n    " + ",\n    ".join(repr(c) for c in self.commands) + "\n]"
            if self.commands
            else "[]"
        )
        return f"CompUnit(commands={commands_str})"


class Command:
    def __init__(
        self,
        name: str,
        args: list["Argument"],
        *,
        index: int,
        span: Span,
        name_span: Span,
        lparen_pos: int,
        rparen_pos: int,
        args_span: Span,
        dir: str,
    ):
        self.name = name
        self.args = args
        self.index = index
        self.span = span
        self.name_span = name_span
        self.lparen_pos = lparen_pos
        self.rparen_pos = rparen_pos
        self.args_span = args_span
        self.dir = dir

    @property
    def arg_count(self):
        return len(self.args)

    def __eq__(self, other):
        return isinstance(other, Command) and self.index == other.index

    def __hash__(self):
        return hash(self.index)

    def __str__(self):
        args_str = " ".join(str(a) for a in self.args)
        return f"{self.name}({args_str})"

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.name)}, {repr(self.args)})"


class Expression(AbstractBaseClass):
    def __init__(self, *, span: Span | None = None, is_const: bool = False):
        self.span = span
        self.is_const = is_const

    @property
    def is_unknown_value(self):
        return isinstance(self, UnknownValue)

    @property
    def is_undefined_value(self):
        return isinstance(self, UndefinedValue)

    @abstractmethod
    def __eq__(self, other) -> bool: ...

    @abstractmethod
    def __hash__(self) -> int: ...

    def __str__(self):
        return self.to_string()

    @abstractmethod
    def __repr__(self) -> str: ...

    def to_string(self, *, force_quotes: bool | None = None):
        def should_be_quoted(e: Expression, /):
            if isinstance(e, StringConcat):
                for operand in e.operands:
                    if should_be_quoted(operand):
                        return True
            elif isinstance(e, LiteralValue):
                if re.match(r"^(.*?[;\s\\].*?|)$", e.value):
                    return True
            return False

        if force_quotes is None and should_be_quoted(self):
            force_quotes = True

        return self._to_string(force_quotes=force_quotes)

    @abstractmethod
    def _to_string(self, *, force_quotes: bool | None = None) -> str: ...

    def has_literal_value(self, *values: str, **kwargs: typing.Any):
        if not isinstance(self, LiteralValue):
            return False

        case_sensitive: bool = kwargs.get("case_sensitive", True)
        case: typing.Literal["upper", "lower"] | None = kwargs.get("case", None)

        if case == "upper" and self.value.upper() != self.value:
            return False
        elif case == "lower" and self.value.lower() != self.value:
            return False

        if values:
            if case_sensitive:
                return self.value in values
            else:
                return self.value.lower() in (v.lower() for v in values)
        else:
            return True


class Argument(Expression):
    def __init__(
        self,
        expr: Expression,
        *,
        index: int,
        span: Span,
        quoted: bool,
        should_store: bool = False,
    ):
        super().__init__(span=expr.span, is_const=expr.is_const)
        self.expr = expr
        self.index = index
        self.span = span
        self.quoted = quoted
        self.should_store = should_store

    def __eq__(self, other):
        return self is other

    def __hash__(self):
        return hash(id(self))

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.expr)}, quoted={self.quoted}, should_store={self.should_store})"

    def _to_string(self, *, force_quotes: bool | None = None) -> str:
        return self.expr.to_string(
            force_quotes=self.quoted if force_quotes is None else force_quotes
        )

    def try_set_token_type(self, token_type: TokenType | None):
        if isinstance(self.expr, LiteralValue):
            self.expr.set_token_type(token_type)
            return True
        return False

    def test_keyword(self, *values: str):
        result = self.expr.has_literal_value(case="upper")
        if not result:
            return False
        assert isinstance(self.expr, LiteralValue)
        for value in values:
            result = False
            if self.expr.has_literal_value(value, case_sensitive=True):
                result = True
                break
        if result:
            self.try_set_token_type("keyword")
        return result


class ErrorExpression(Expression):
    def __init__(self, *, span: Span | None = None):
        super().__init__(span=span)

    def __eq__(self, other):
        return False

    def __hash__(self):
        return hash((type(self),))

    def __repr__(self):
        return "ErrorExpression"

    def _to_string(self, *, force_quotes: bool | None = None):
        return "<error>"


class UnknownValue(Expression):
    def __init__(self, type_: typing.Any | None = None):
        from .semantics import Type, Any

        super().__init__()
        self.type: Type = type_ or Any()

    def __eq__(self, other):
        return isinstance(other, UnknownValue)

    def __hash__(self):
        return hash((type(self),))

    def __repr__(self):
        return "UnknownValue"

    def _to_string(self, *, force_quotes: bool | None = None):
        return "<unknown>"


class UndefinedValue(Expression):
    def __init__(self):
        super().__init__()

    def __eq__(self, other):
        return isinstance(other, UndefinedValue)

    def __hash__(self):
        return hash((type(self),))

    def __repr__(self):
        return "UndefinedValue"

    def _to_string(self, *, force_quotes: bool | None = None):
        return "<undefined>"


class VarExpansion(Expression):
    def __init__(self, var_name_expr: Expression, *, span: Span | None = None):
        super().__init__(span=span or var_name_expr.span)
        self.var_name_expr = var_name_expr

    def __eq__(self, other):
        return (
            isinstance(other, VarExpansion)
            and self.var_name_expr == other.var_name_expr
        )

    def __hash__(self):
        return hash((type(self), self.var_name_expr))

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.var_name_expr)})"

    def _to_string(self, *, force_quotes: bool | None = None):
        if force_quotes:
            return f'"${{{self.var_name_expr._to_string(force_quotes=False)}}}"'
        else:
            return f"${{{self.var_name_expr._to_string(force_quotes=force_quotes)}}}"


class LiteralValue(Expression):
    def __init__(self, value: str, *, token: Token | None = None):
        super().__init__(span=token.span if token else None, is_const=True)
        self.value = value
        self.token = token

    def __eq__(self, other):
        return isinstance(other, LiteralValue) and self.value == other.value

    def __hash__(self):
        return hash((type(self), self.value))

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.value)})"

    def _to_string(self, *, force_quotes: bool | None = None):
        value_str = self.value

        def escape_cmake_string(s: str):
            return (
                s.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("$", "\\$")
                .replace(";", "\\;")
            )

        if force_quotes:
            return f'"{escape_cmake_string(value_str)}"'
        elif force_quotes is False:
            return value_str
        else:
            return (
                '"' + escape_cmake_string(value_str) + '"'
                if re.match(r"^(.*?[;\s\\].*?|)$", self.value)
                else value_str
            )

    def set_token_type(self, token_type: TokenType | None):
        assert (
            self.token
        ), "Attempting to set token type on a literal value without a token"
        self.token.token_type = token_type


class StringConcat(Expression):
    def __init__(self, operands: list[Expression]):
        super().__init__(
            span=(
                Span(
                    min(o.span.start for o in operands if o.span),
                    max(o.span.end for o in operands if o.span),
                )
                if operands and all(o.span for o in operands)
                else None
            ),
            is_const=all(o.is_const for o in operands),
        )

        self.operands: list[Expression] = []
        for operand in operands:
            if isinstance(operand, StringConcat):
                self.operands.extend(operand.operands)
            else:
                self.operands.append(operand)

    def __eq__(self, other):
        return isinstance(other, StringConcat) and self.operands == other.operands

    def __hash__(self):
        return hash((type(self), *self.operands))

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.operands)})"

    def _to_string(self, *, force_quotes: bool | None = None):
        if force_quotes:
            operands_str = "".join(
                o._to_string(force_quotes=False) for o in self.operands
            )
            return f'"{operands_str}"'
        else:
            return "".join(
                o._to_string(force_quotes=force_quotes) for o in self.operands
            )


class ExprList(Expression):
    def __init__(self, elements: list[Expression]):
        super().__init__(
            span=(
                Span(
                    min(e.span.start for e in elements if e.span),
                    max(e.span.end for e in elements if e.span),
                )
                if elements and all(e.span for e in elements)
                else None
            ),
            is_const=all(e.is_const for e in elements),
        )
        self.elements = elements.copy()

    def __eq__(self, other):
        return isinstance(other, ExprList) and self.elements == other.elements

    def __hash__(self):
        return hash((type(self), *self.elements))

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.elements)})"

    def _to_string(self, *, force_quotes: bool | None = None):
        wrapper = '"' if force_quotes else ""
        return (
            wrapper
            + ";".join(e._to_string(force_quotes=force_quotes) for e in self.elements)
            + wrapper
        )


class ListConcat(Expression):
    def __init__(
        self,
        operands: list[Expression],
        *,
        span: Span | None = None,
        omit_empty_operands: bool,
    ):
        super().__init__(span=span, is_const=all(o.is_const for o in operands))
        self.operands = operands.copy()
        self.omit_empty_operands = omit_empty_operands

    def __eq__(self, other):
        return (
            isinstance(other, ListConcat)
            and self.operands == other.operands
            and self.omit_empty_operands == other.omit_empty_operands
        )

    def __hash__(self):
        return hash((type(self), *self.operands, self.omit_empty_operands))

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.operands)}, omit_empty_operands={self.omit_empty_operands})"

    def _to_string(self, *, force_quotes: bool | None = None):
        wrapper = "" if force_quotes is False else '"'
        return (
            wrapper
            + ";".join(l._to_string(force_quotes=False) for l in self.operands)
            + wrapper
        )


class Statement(AbstractBaseClass):
    def __init__(self, cmd: Command | None):
        self._cmd = cmd
        self.dir = cmd.dir if cmd else "default"
        self.error: bool = False
        self.subCommandDict: dict[str, list[Argument]] = {}

    @property
    def cmd(self):
        assert not isinstance(
            self, PseudoStmt
        ), "Attempting to access the command of a pseudo statement"
        assert self._cmd
        return self._cmd

    @property
    def blocks(self):
        yield from list[BlockStmt]()

    def __eq__(self, other):
        return id(self) == id(other)

    def __hash__(self):
        return hash(id(self))

    def __repr__(self):
        return self.cmd.name


class BlockStmt(Statement):
    def __init__(self):
        super().__init__(None)
        self.statements: list[Statement] = []

    def append_stmt(self, stmt: Statement, /):
        self.statements.append(stmt)

    def remove_stmt(self, stmt: Statement, /):
        self.statements.remove(stmt)


class PseudoStmt(Statement):
    def __init__(self, label: str, dir: str):
        super().__init__(None)
        self.label = label
        self.dir = dir

    def __repr__(self):
        return self.label


class CommandStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)


class MacroStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.body = BlockStmt()
        self.macro_name_expr: Expression
        self.param_name_exprs: list[Expression]

    @property
    def blocks(self):
        yield self.body


class IfStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.then_body = BlockStmt()
        self.elseif_branches: list[ElseifStmt] = []
        self.else_body: BlockStmt | None = None

    @property
    def blocks(self):
        yield self.then_body
        for elseif_branch in self.elseif_branches:
            yield elseif_branch.body
        if self.else_body:
            yield self.else_body

    def add_elseif_branch(self, cmd: Command):
        elseif_branch = ElseifStmt(cmd)
        self.elseif_branches.append(elseif_branch)
        return elseif_branch


class ElseifStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.body = BlockStmt()


class WhileStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.body = BlockStmt()
        self.header_stmt: Statement

    @property
    def blocks(self):
        yield self.body


class ForeachStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.body = BlockStmt()
        self.subcommand: typing.Literal["", "RANGE", "IN", "IN ZIP_LISTS"] | None = None
        self.loop_var_names: list[Expression]
        self.loop_list_exprs: list[Expression]
        self.header_stmt: Statement

    @property
    def blocks(self):
        yield self.body


class BreakStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)


class ContinueStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)


class EndStmt(Statement):
    def __init__(self, cmd: Command, stmt: Statement):
        super().__init__(cmd)
        self.stmt = stmt


class SetStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.lval_name_expr: Expression
        self.rval: Expression
        self.parent_scope: bool = False
        self.subCommandDict: dict[str, list[Argument]] = {}


class ListStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subcommand: typing.Literal["APPEND", "FIND"] | None = None
        self.list_name_expr: Expression
        self.append_arg_list: ExprList
        self.find_value_expr: Expression
        self.out_var_name_expr: Expression


class MathStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.out_var_name_expr: Expression
        self.math_expr: Expression


class MessageStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.values: list[Expression]


class FileStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subcommand: typing.Literal["GLOB", "GLOB_RECURSE", "GLOB",  "GLOB_RECURSE", "REAL_PATH","RELATIVE_PATH", "TO_CMAKE_PATH", "TO_NATIVE_PATH","COPY", "INSTALL","MAKE_DIRECTORY",] | None = None
        self.subCommandDict: dict[str, list[Argument]] = {}
        self.out_var_name_expr: Expression
        self.filename_expr: Expression


class AddLibraryStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subcommand: typing.Literal["STATIC", "SHARED", "MODULE"] | None = None
        self.subCommandDict: dict[str, list[Argument]] = {}


class AddSubDirectoryStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class IncludeStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class IncludeDirectoriesStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class AddExecutableStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class InstallStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class AuxSourceStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.lval_name_expr: Expression
        self.subCommandDict: dict[str, list[Argument]] = {}


class TargetInlcudeDirectoriesStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class TargetLinkDirectoriesStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class TargetSourcesStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class GetTargetPropertyStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}
        self.out_var_name_expr: Expression
        self.property_name_expr: str


class GetPropertyStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}
        self.out_var_name_expr: Expression
        self.property_name_expr: str


class AddCustomCommandStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class FindFileStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class SetTargetPropertyStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class ConfigureFileStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.subCommandDict: dict[str, list[Argument]] = {}


class StringStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.out_var_name_expr: Expression
        self.subCommandDict: dict[str, list[Argument]] = {}


class GetFilenameComponentStmt(Statement):
    def __init__(self, cmd: Command):
        super().__init__(cmd)
        self.out_var_name_expr: Expression
        self.subCommandDict: dict[str, list[Argument]] = {}
