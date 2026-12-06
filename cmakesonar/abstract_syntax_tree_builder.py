"""Build a statement-level abstract syntax tree from parsed CMake commands."""

from cmakesonar.models import *
from cmakesonar.common import typing

def build_abstract_syntax_tree(comp_unit: CompUnit, *, issues: dict[str, list[Issue]]):
    root_block = BlockStmt()
    stmt_stack: list[Statement] = []
    block_stack: list[BlockStmt] = [root_block]

    def emit_unclosed_block_error(cmd: Command):
        raise CMakeStructureError(
            f"Missing 'end{cmd.name}()' to terminate '{cmd.name}' block",
            cmd.span,
        )

    for cmd in comp_unit.commands:

        def ensure_stmt_stack_top(expected: str | None):
            if any(s.cmd.name == expected for s in stmt_stack):
                while stmt_stack and stmt_stack[-1].cmd.name != expected:
                    stack_top_cmd = stmt_stack[-1].cmd
                    stmt_stack.pop()
                    block_stack.pop()
                    try:
                        emit_unclosed_block_error(stack_top_cmd)
                    except CMakeError as err:
                        if cmd.dir not in issues:
                            dir = cmd.dir if cmd.dir else "default"
                            issues[dir] = []
                        issues[dir].append(err)
            if (expected is None and stmt_stack) or (
                expected is not None
                and (not stmt_stack or stmt_stack[-1].cmd.name != expected)
            ):
                raise CMakeStructureError(f"Mismatched '{cmd.name}' command", cmd.span)

        try:
            if cmd.name == "if":
                if_stmt = _parse_stmt(IfStmt(cmd), issues=issues)
                block_stack[-1].append_stmt(if_stmt)
                stmt_stack.append(if_stmt)
                block_stack.append(if_stmt.then_body)
            elif cmd.name == "else":
                ensure_stmt_stack_top("if")
                assert isinstance(
                    stmt_stack[-1], IfStmt
                ), "Expected IfStatement on top of stack"
                stmt_stack[-1].else_body = BlockStmt()
                block_stack[-1] = stmt_stack[-1].else_body
            elif cmd.name == "elseif":
                ensure_stmt_stack_top("if")
                assert isinstance(
                    stmt_stack[-1], IfStmt
                ), "Expected IfStatement on top of stack"
                elseif_branch = stmt_stack[-1].add_elseif_branch(cmd)
                block_stack[-1] = elseif_branch.body
            elif cmd.name == "endif":
                ensure_stmt_stack_top("if")
                end_stmt = _parse_stmt(EndStmt(cmd, stmt_stack[-1]), issues=issues)
                stmt_stack.pop()
                block_stack.pop()
                block_stack[-1].append_stmt(end_stmt)
            elif cmd.name == "while":
                while_stmt = _parse_stmt(WhileStmt(cmd), issues=issues)
                block_stack[-1].append_stmt(while_stmt)
                stmt_stack.append(while_stmt)
                block_stack.append(while_stmt.body)
            elif cmd.name == "endwhile":
                ensure_stmt_stack_top("while")
                end_stmt = _parse_stmt(EndStmt(cmd, stmt_stack[-1]), issues=issues)
                stmt_stack.pop()
                block_stack.pop()
                block_stack[-1].append_stmt(end_stmt)
            elif cmd.name == "foreach":
                foreach_stmt = _parse_stmt(ForeachStmt(cmd), issues=issues)
                block_stack[-1].append_stmt(foreach_stmt)
                stmt_stack.append(foreach_stmt)
                block_stack.append(foreach_stmt.body)
            elif cmd.name == "endforeach":
                ensure_stmt_stack_top("foreach")
                end_stmt = _parse_stmt(EndStmt(cmd, stmt_stack[-1]), issues=issues)
                stmt_stack.pop()
                block_stack.pop()
                block_stack[-1].append_stmt(end_stmt)
            elif cmd.name == "break":
                break_stmt = _parse_stmt(BreakStmt(cmd), issues=issues)
                block_stack[-1].append_stmt(break_stmt)
            elif cmd.name == "continue":
                continue_stmt = _parse_stmt(ContinueStmt(cmd), issues=issues)
                block_stack[-1].append_stmt(continue_stmt)
            elif cmd.name == "macro":
                macro_stmt = _parse_stmt(MacroStmt(cmd), issues=issues)
                block_stack[-1].append_stmt(macro_stmt)
                stmt_stack.append(macro_stmt)
                block_stack.append(macro_stmt.body)
            elif cmd.name == "endmacro":
                ensure_stmt_stack_top("macro")
                end_stmt = _parse_stmt(EndStmt(cmd, stmt_stack[-1]), issues=issues)
                stmt_stack.pop()
                block_stack.pop()
                block_stack[-1].append_stmt(end_stmt)
            else:
                stmt_class_map = {
                    "set": SetStmt,
                    "unset": SetStmt,
                    "list": ListStmt,
                    "math": MathStmt,
                    "file": FileStmt,
                    "message": MessageStmt,
                    "add_subdirectory": AddSubDirectoryStmt,
                    "include": IncludeStmt,
                    "include_directories": IncludeDirectoriesStmt,
                    "add_library": AddLibraryStmt,
                    "add_executable": AddExecutableStmt,
                    "install": InstallStmt,
                    "aux_source_directory": AuxSourceStmt,
                    "target_include_directories":TargetInlcudeDirectoriesStmt,
                    "target_link_directories": TargetLinkDirectoriesStmt,
                    "target_sources": TargetSourcesStmt,
                    "get_property": GetPropertyStmt,
                    "get_target_property": GetTargetPropertyStmt,
                    "add_custom_command": AddCustomCommandStmt,
                    "find_file": FindFileStmt,
                    "set_target_properties":SetTargetPropertyStmt,
                    "configure_file":ConfigureFileStmt,
                    "string": StringStmt,
                    "get_filename_component": GetFilenameComponentStmt,
                }
                if cmd.name in stmt_class_map:
                    stmt = stmt_class_map.get(cmd.name, CommandStmt)(cmd)
                else:
                    stmt = CommandStmt(cmd)

                stmt = _parse_stmt(stmt, issues=issues)
                block_stack[-1].append_stmt(stmt)

        except CMakeError as err:
            if stmt.dir not in issues:
                issues[stmt.dir] = []
            issues[stmt.dir].append(err)

    while stmt_stack:
        stack_top_command = stmt_stack[-1].cmd
        stmt_stack.pop()
        block_stack.pop()
        try:
            emit_unclosed_block_error(stack_top_command)
        except CMakeError as err:
            if stmt.dir not in issues:
                issues[stmt.dir] = []
            issues[stmt.dir].append(err)
    assert (
        len(block_stack) == 1 and block_stack[-1] is root_block
    ), "Stack state validation failed"

    return root_block

StmtT = typing.TypeVar("StmtT", bound=Statement)

def _parse_stmt(stmt: StmtT, *, issues: dict[str, list[Issue]]) -> StmtT:
    try:
        return _parse_stmt_inner(stmt)
    except CMakeError as err:
        if stmt.dir not in issues:
            issues[stmt.dir] = []
        issues[stmt.dir].append(err)
        stmt.error = True
        return stmt


def _parse_stmt_inner(stmt: StmtT) -> StmtT:
    cmd = stmt.cmd

    if isinstance(stmt, MacroStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                "Too few arguments for 'macro' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        name_arg = cmd.args[0]
        stmt.macro_name_expr = name_arg.expr
        if not name_arg.try_set_token_type("macro_name"):
            raise CMakeArgumentError("Macro name must be a literal", cmd.args[0].span)
        param_args = cmd.args[1:]
        stmt.param_name_exprs = [pa.expr for pa in param_args]
        for i, param_name_arg in enumerate(param_args, 1):
            if not param_name_arg.try_set_token_type("variable_name"):
                raise CMakeTypeError(
                    f"Macro parameter name must be a literal", cmd.args[i].span
                )
    elif isinstance(stmt, IfStmt):
        key_words = [
            "NOT",
            "AND", 
            "OR",

            "DEFINED",
            "COMMAND",
            "POLICY", 
            "TARGET",
            "TEST",

            "EXISTS",
            "IS_DIRECTORY", 
            "IS_SYMLINK",
            "IS_ABSOLUTE",
            "IS_NEWER_THAN",

            "STREQUAL",
            "STRLESS", 
            "STRLESS_EQUAL",
            "STRGREATER",
            "STRGREATER_EQUAL",

            "EQUAL",
            "LESS",
            "LESS_EQUAL", 
            "GREATER",
            "GREATER_EQUAL",

            "VERSION_EQUAL",
            "VERSION_LESS",
            "VERSION_LESS_EQUAL",
            "VERSION_GREATER", 
            "VERSION_GREATER_EQUAL",

            "MATCHES",

            "IN_LIST"
        ]
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)

    elif isinstance(stmt, ForeachStmt):
        if cmd.arg_count < 2:
            raise CMakeArgumentError(
                "Too few arguments for 'foreach' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )

        loop_var_count = 1
        iter_zip_lists = False

        key_words = [
            "ITEMS",
            "ZIP_LISTS",
            "LISTS",
            "ITEMS",
            "IN"
        ]
        if cmd.args[0].test_keyword(*key_words):
            raise CMakeTypeError(
                "Argument 1 in foreach key_words",
                cmd.args[0].span,
            )
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args[1:]:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)

        for i, arg in enumerate(cmd.args[1:], 1):
            if arg.test_keyword("IN") and cmd.args[i + 1].test_keyword(
                "LISTS", "ITEMS", "ZIP_LISTS"
            ):
                iter_zip_lists = cmd.args[i + 1].test_keyword("ZIP_LISTS")
                loop_var_count = i
                break

        loop_var_name_args = cmd.args[:loop_var_count]
        for i, loop_var_name_arg in enumerate(loop_var_name_args):
            if not loop_var_name_arg.try_set_token_type("variable_name"):
                raise CMakeArgumentError(
                    "Loop variable name must be a literal", cmd.args[i].span
                )
        stmt.loop_var_names = [la.expr for la in loop_var_name_args]
        stmt.loop_list_exprs = []

        if not iter_zip_lists and len(stmt.loop_var_names) != 1:
            raise CMakeArgumentError(
                "Too many loop variables",
                Span(
                    cmd.args[0].span.start,
                    cmd.args[loop_var_count - 1].span.end,
                    inner_spans=[a.span for a in cmd.args[:loop_var_count]],
                ),
            )

        if iter_zip_lists:
            stmt.subcommand = "IN ZIP_LISTS"
            for list_arg in cmd.args[loop_var_count + 2 :]:
                list_arg.try_set_token_type("variable_name")
                stmt.loop_list_exprs.append(VarExpansion(list_arg.expr))
            if len(stmt.loop_var_names) != len(stmt.loop_list_exprs):
                raise CMakeArgumentError(
                    "Loop variable and list count mismatch",
                    Span(
                        cmd.args[0].span.start,
                        cmd.args[-1].span.end,
                        inner_spans=[a.span for a in cmd.args[:loop_var_count]]
                        + [a.span for a in cmd.args[loop_var_count + 2 :]],
                    ),
                )
        elif cmd.args[1].test_keyword("RANGE"):
            stmt.subcommand = "RANGE"
            stmt.loop_list_exprs.append(UnknownValue(List(NumLike())))
        elif cmd.args[1].test_keyword("IN"):
            stmt.subcommand = "IN"
            if cmd.arg_count < 3:
                raise CMakeArgumentError(
                    "Too few arguments for 'foreach(IN)' command",
                    cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                )
            if not cmd.args[2].test_keyword("LISTS", "ITEMS"):
                raise CMakeArgumentError(
                    "Argument 3 of 'foreach(IN)' command must be a keyword",
                    span=cmd.args[2].span,
                )
            list_args: list[Argument] = []
            i = 3
            if cmd.args[2].test_keyword("LISTS"):
                while i < cmd.arg_count and not cmd.args[i].test_keyword("ITEMS"):
                    list_arg = cmd.args[i]
                    list_arg.try_set_token_type("variable_name")
                    list_args.append(list_arg)
                    i = i + 1
                i += 1
            item_args = cmd.args[i:]
            stmt.loop_list_exprs.append(
                ListConcat(
                    typing.cast(
                        list[Expression],
                        [VarExpansion(la.expr) for la in list_args]
                        + [ia.expr for ia in item_args]
                    ),
                    omit_empty_operands=True,
                )
            )
        else:
            stmt.subcommand = ""
            stmt.loop_list_exprs.append(
                ExprList(typing.cast(list[Expression], cmd.args[1:]))
            )

    elif isinstance(stmt, (EndStmt, BreakStmt, ContinueStmt)):
        pass

    elif isinstance(stmt, SetStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                f"Too few arguments for '{cmd.name}' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        lval_name_arg = cmd.args[0]
        stmt.lval_name_expr = lval_name_arg.expr
        lval_name_arg.try_set_token_type("variable_name")
        if cmd.name == "unset":
            options = cmd.args[1:]
            if options and (
                len(options) != 1 or not options[0].test_keyword("CACHE", "PARENT_SCOPE")
            ):
                raise CMakeArgumentError(
                    "Expected at most one 'CACHE' or 'PARENT_SCOPE' option for 'unset'",
                    cmd.span.with_inner_spans(*(arg.span for arg in options)),
                )
            stmt.parent_scope = bool(options and options[0].test_keyword("PARENT_SCOPE"))
            stmt.rval = UndefinedValue()
            return stmt

        key_words = ["CACHE", "FORCE", "PARENT_SCOPE", "PATH", "STRING", "FILEPATH"]
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args[1:]:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)
        stmt.parent_scope = "PARENT_SCOPE" in stmt.subCommandDict
        if "CACHE" in stmt.subCommandDict:
            if "PATH" in stmt.subCommandDict or "FILEPATH" in stmt.subCommandDict:
                t = Path().absolute()
                t.trailing_slash_flag= FlagParam.FALSE
                stmt.rval = UnknownValue(t)
            elif "STRING" in stmt.subCommandDict:
                stmt.rval = stmt.subCommandDict["default"][0].expr if stmt.subCommandDict["default"] !=[] else UndefinedValue()
            else:
                stmt.rval = UnknownValue()
        else:
            rval_args = stmt.subCommandDict["default"]
            for rval_arg in rval_args:
                rval_arg.should_store = True
            if len(rval_args) == 1:
                stmt.rval = rval_args[0]
            else:
                stmt.rval = ExprList(typing.cast(list[Expression], rval_args))

    elif isinstance(stmt, ListStmt):
        if cmd.arg_count < 2:
            raise CMakeArgumentError(
                f"Too few arguments for '{cmd.name}' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        kw_arg = cmd.args[0]
        if kw_arg.test_keyword("APPEND"):
            stmt.subcommand = "APPEND"
            list_name_arg = cmd.args[1]
            list_name_arg.try_set_token_type("variable_name")
            stmt.list_name_expr = list_name_arg.expr
            elem_args = cmd.args[2:]
            for elem_arg in elem_args:
                elem_arg.should_store = True
            stmt.append_arg_list = ExprList(typing.cast(list[Expression], elem_args))
        elif kw_arg.test_keyword("FIND"):
            if cmd.arg_count != 4:
                raise CMakeArgumentError(
                    "'list(FIND)' takes 3 arguments",
                    cmd.span.with_inner_spans(*(a.span for a in cmd.args[4:])),
                )
            stmt.subcommand = "FIND"
            list_name_arg = cmd.args[1]
            list_name_arg.try_set_token_type("variable_name")
            stmt.list_name_expr = list_name_arg.expr
            stmt.find_value_expr = cmd.args[2].expr
            out_var_name_arg = cmd.args[3]
            if not out_var_name_arg.try_set_token_type("variable_name"):
                raise CMakeArgumentError(
                    "Out variable name must be a literal", cmd.args[3].span
                )
            stmt.out_var_name_expr = out_var_name_arg.expr
        else:
            raise CMakeArgumentError(
                "Argument 1 of 'list' command must be a keyword",
                cmd.args[0].span,
            )

    elif isinstance(stmt, MathStmt):
        if not cmd.args[0].test_keyword("EXPR"):
            raise CMakeArgumentError(
                "Argument 1 of 'math' command must be a keyword",
                cmd.args[0].span,
            )
        if cmd.arg_count < 3:
            raise CMakeArgumentError(
                "Too few arguments for 'math(EXPR)' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        out_var_name_arg = cmd.args[1]
        if not out_var_name_arg.try_set_token_type("variable_name"):
            raise CMakeArgumentError(
                "Out variable name must be a literal", cmd.args[1].span
            )
        stmt.out_var_name_expr = out_var_name_arg.expr
        stmt.math_expr = cmd.args[2].expr

    elif isinstance(stmt, FileStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                "Too few arguments for 'file' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )

        if cmd.args[0].test_keyword("GLOB", "GLOB_RECURSE"):
            if cmd.args[0].test_keyword("GLOB"):
                stmt.subcommand = "GLOB"
                stmt.subCommandDict[stmt.subcommand] = cmd.args[2:]
            elif cmd.args[0].test_keyword("GLOB_RECURSE"):
                stmt.subcommand = "GLOB_RECURSE"
                stmt.subCommandDict[stmt.subcommand] = cmd.args[2:]

            if cmd.arg_count < 2:
                raise CMakeArgumentError(
                    "Too few arguments for 'file(GLOB)' command",
                    cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                )

            out_var_name_arg = cmd.args[1]
            if not out_var_name_arg.try_set_token_type("variable_name"):
                raise CMakeArgumentError(
                    "Out variable name must be a literal", cmd.args[1].span
                )
            stmt.out_var_name_expr = out_var_name_arg.expr
            key_words = [
                "RELATIVE"
            ]
            current_key = "default"
            stmt.subCommandDict[current_key] = []
            for arg in cmd.args[2:]:
                if arg.test_keyword(*key_words):
                    current_key = arg.expr.to_string()
                    if current_key not in stmt.subCommandDict:
                        stmt.subCommandDict[current_key] = []
                else:
                    stmt.subCommandDict[current_key].append(arg)
        elif cmd.args[0].test_keyword("REAL_PATH","RELATIVE_PATH","TO_CMAKE_PATH", "TO_NATIVE_PATH","COPY", "INSTALL"):
            if cmd.args[0].test_keyword("REAL_PATH"):
                stmt.subcommand = "REAL_PATH"
                if cmd.arg_count != 3:
                    raise CMakeArgumentError(
                        "file(REAL_PATH) requires exactly two arguments: path and variable",
                        cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                    )

                stmt.filename_expr = cmd.args[1].expr
                out_var_name_arg = cmd.args[2]
                if not out_var_name_arg.try_set_token_type("variable_name"):
                    raise CMakeArgumentError(
                        "Out variable name must be a literal", cmd.args[2].span
                    )
                stmt.out_var_name_expr = out_var_name_arg.expr

            elif cmd.args[0].test_keyword("RELATIVE_PATH"):
                stmt.subcommand = "RELATIVE_PATH"
                if cmd.arg_count != 4:
                    raise CMakeArgumentError(
                        "file(RELATIVE_PATH) requires exactly three arguments: variable, directory, file",
                        cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                    )

                out_var_name_arg = cmd.args[1]
                if not out_var_name_arg.try_set_token_type("variable_name"):
                    raise CMakeArgumentError(
                        "Out variable name must be a literal", cmd.args[1].span
                    )
                stmt.out_var_name_expr = out_var_name_arg.expr
                stmt.subCommandDict["DIRECTORY"] = [cmd.args[2]]
                stmt.subCommandDict["FILE"] = [cmd.args[3]]

            elif cmd.args[0].test_keyword("TO_CMAKE_PATH", "TO_NATIVE_PATH"):
                if cmd.args[0].test_keyword("TO_CMAKE_PATH"):
                    stmt.subcommand = "TO_CMAKE_PATH"
                else:
                    stmt.subcommand = "TO_NATIVE_PATH"

                if cmd.arg_count != 3:
                    raise CMakeArgumentError(
                        f"file({stmt.subcommand}) requires exactly two arguments: path and variable",
                        cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                    )

                stmt.filename_expr = cmd.args[1].expr
                out_var_name_arg = cmd.args[2]
                if not out_var_name_arg.try_set_token_type("variable_name"):
                    raise CMakeArgumentError(
                        "Out variable name must be a literal", cmd.args[2].span
                    )
                stmt.out_var_name_expr = out_var_name_arg.expr

            elif cmd.args[0].test_keyword("COPY", "INSTALL"):
                if cmd.args[0].test_keyword("COPY"):
                    stmt.subcommand = "COPY"
                else:
                    stmt.subcommand = "INSTALL"

                if cmd.arg_count < 2:
                    raise CMakeArgumentError(
                        f"Too few arguments for 'file({stmt.subcommand})' command",
                        cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                    )

                key_words = [
                    "DESTINATION", 
                    "FILE_PERMISSIONS", 
                    "DIRECTORY_PERMISSIONS",
                    "NO_SOURCE_PERMISSIONS", 
                    "USE_SOURCE_PERMISSIONS", 
                    "FILES_MATCHING",
                    "PATTERN", 
                    "REGEX", 
                    "EXCLUDE", 
                    "PERMISSIONS", 
                    "FOLLOW_SYMLINKS"
                ]
                current_key = stmt.subcommand
                stmt.subCommandDict[current_key] = []
                for arg in cmd.args[1:]:
                    if arg.test_keyword(*key_words):
                        current_key = arg.expr.to_string()
                        if current_key not in stmt.subCommandDict:
                            stmt.subCommandDict[current_key] = []
                    else:
                        stmt.subCommandDict[current_key].append(arg)
            elif cmd.args[0].test_keyword("MAKE_DIRECTORY"):
                stmt.subcommand = "MAKE_DIRECTORY"
                if cmd.arg_count < 2:
                    raise CMakeArgumentError(
                        "Too few arguments for 'file(MAKE_DIRECTORY)' command",
                        cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                    )
                stmt.subCommandDict["DIRECTORIES"] = cmd.args[1:]
        elif cmd.args[0].test_keyword(
            "REMOVE",
            "REMOVE_RECURSE",
            "RENAME",
            "WRITE",
            "APPEND",
        ):  
            if cmd.arg_count < 2:
                    raise CMakeArgumentError(
                        f"Too few arguments for 'file({stmt.subcommand})' command",
                        cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                    )
            if cmd.args[0].test_keyword("REMOVE") or cmd.args[0].test_keyword("REMOVE_RECURSE"):
                current_key = "REMOVE"
                stmt.subCommandDict[current_key] = cmd.args[1:2]
            elif cmd.args[0].test_keyword("RENAME"):
                current_key = "RENAME"
                stmt.subCommandDict[current_key] = cmd.args[1:3]
            elif cmd.args[0].test_keyword("WRITE") or cmd.args[0].test_keyword("APPEND"):
                current_key = "WRITE"
                stmt.subCommandDict[current_key] = cmd.args[1:2]

            if cmd.arg_count < 2:
                raise CMakeArgumentError(
                    f"Too few arguments for 'file({stmt.subcommand})' command",
                    cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                )
            stmt.subCommandDict["default"] = cmd.args[1:]

        else:
            cmd.args[0].test_keyword(
                "READ",
                "STRINGS",
                "TIMESTAMP",
                "WRITE",
                "APPEND",
                "TOUCH",
                "TOUCH_NOCREATE",
                "GENERATE",
                "CONFIGURE",
                "MAKE_DIRECTORY",
                "REMOVE",
                "REMOVE_RECURSE",
                "RENAME",
                "COPY_FILE",
                "COPY",
                "INSTALL",
                "SIZE",
                "READ_SYMLINK",
                "CREATE_LINK",
                "CHMOD",
                "CHMOD_RECURSE",
                "REAL_PATH",
                "RELATIVE_PATH",
                "TO_CMAKE_PATH",
                "TO_NATIVE_PATH",
                "DOWNLOAD",
                "UPLOAD",
                "LOCK",
                "ARCHIVE_CREATE",
                "ARCHIVE_EXTRACT",
                "GET_RUNTIME_DEPENDENCIES",
            )

    elif isinstance(stmt, MessageStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                "Too few arguments for 'message' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )

        if cmd.args[0].test_keyword("STATUS", "WARNING"):
            value_args = cmd.args[1:]
        else:
            value_args = cmd.args

        stmt.values = [va.expr for va in value_args]

    elif isinstance(stmt, AddSubDirectoryStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                "Too few arguments for 'add_subdirectory' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        if cmd.args[-1].test_keyword("EXCLUDE_FROM_ALL"):
            stmt.subCommandDict["EXCLUDE_FROM_ALL"] = list[Argument]()
            stmt.subCommandDict["default"] = cmd.args[:-1]
        else:
            stmt.subCommandDict["default"] = cmd.args

    elif isinstance(stmt, IncludeStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                "Too few arguments for 'include' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        stmt.subCommandDict["default"] = cmd.args
    elif isinstance(stmt, IncludeDirectoriesStmt):
        if cmd.arg_count < 1:
            raise CMakeArgumentError(
                "Too few arguments for 'include_directories' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        stmt.subCommandDict["default"] = cmd.args
    elif isinstance(stmt, AddLibraryStmt):
        if cmd.arg_count < 2:
            raise CMakeArgumentError(
                "Too few arguments for 'add_library' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        if cmd.args[1].test_keyword("SHARED", "STATIC", "MODULE"):
            stmt.subCommandDict["default"] = cmd.args[2:]
        else:
            stmt.subCommandDict["default"] = cmd.args[1:]
    elif isinstance(stmt, AddExecutableStmt):
        if cmd.arg_count < 2:
            raise CMakeArgumentError(
                "Too few arguments for 'add_executable' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        stmt.subCommandDict["default"] = cmd.args[1:]
    elif isinstance(stmt, InstallStmt):
        key_words = [
            "TARGETS",
            "IMPORTED_RUNTIME_ARTIFACTS",
            "FILES",
            "PROGRAMS",
            "DIRECTORY",
            "SCRIPT",
            "CODE",
            "EXPORT",
            "PACKAGE_INFO",
            "RUNTIME_DEPENDENCY_SET",
            "DESTINATION",
            "PERMISSIONS",
            "CONFIGURATIONS",
            "COMPONENT",
            "EXCLUDE_FROM_ALL",
            "NAMELINK_COMPONENT",
            "OPTIONAL",
            "NAMELINK_ONLY",
            "NAMELINK_SKIP",
            "LIBRARY",
            "RUNTIME",
            "FRAMEWORK",
            "ARCHIVE",
            "CONFIGURATIONS",
            "PUBLIC_HEADER",
            "PRIVATE_HEADER",
            "FILE_SET",
        ]
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        take_one = False
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                stmt.subCommandDict.setdefault(current_key, [])
                take_one = current_key == "DESTINATION"
            elif take_one:
                stmt.subCommandDict["DESTINATION"].append(arg)
                take_one = False
                current_key = "default"
            else:
                stmt.subCommandDict[current_key].append(arg)

    elif isinstance(stmt, AuxSourceStmt):
        if cmd.arg_count < 2:
            raise CMakeArgumentError(
                "Too few arguments for 'aux_source_directory' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )
        stmt.subCommandDict["default"] = cmd.args[0:1]
        if not cmd.args[1].try_set_token_type("variable_name"):
            raise CMakeArgumentError(
                "Output variable name must be a literal", cmd.args[0].span
            )
        stmt.lval_name_expr = cmd.args[1].expr
    elif isinstance(stmt, TargetInlcudeDirectoriesStmt) or isinstance(stmt, TargetLinkDirectoriesStmt) or isinstance(stmt, TargetSourcesStmt):
        key_words = [
            "SYSTEM",
            "AFTER",
            "INTERFACE",
            "PUBLIC",
            "PRIVATE",
            "BEFORE",
        ]
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)
    elif isinstance(stmt, GetPropertyStmt):
        if cmd.arg_count < 4:
            raise CMakeArgumentError(
                "Too few arguments for 'get_property' command",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )

        out_var_name_arg = cmd.args[0]
        if not out_var_name_arg.try_set_token_type("variable_name"):
            raise CMakeArgumentError(
                "Output variable name must be a literal", cmd.args[0].span
            )
        stmt.out_var_name_expr = out_var_name_arg.expr

        key_words = [
            "GLOBAL",
            "DIRECTORY", 
            "TARGET",
            "SOURCE",
            "INSTALL",
            "TEST",
            "CACHE",
            "VARIABLE",
            "PROPERTY",
            "SET",
            "DEFINED", 
            "BRIEF_DOCS",
            "FULL_DOCS"
        ]

        current_key = "default"
        stmt.subCommandDict[current_key] = []
        property_found = False

        for i, arg in enumerate(cmd.args[1:], 1):
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                stmt.subCommandDict[current_key] = []

                if arg.test_keyword("PROPERTY") and i + 1 < cmd.arg_count:
                    property_arg = cmd.args[i + 1]
                    stmt.property_name_expr = property_arg.expr.to_string()
                    property_found = True
            else:
                stmt.subCommandDict[current_key].append(arg)

        if not property_found:
            raise CMakeArgumentError(
                "get_property() command requires PROPERTY keyword",
                cmd.span
            )

        scope_keywords = ["GLOBAL", "DIRECTORY", "TARGET", "SOURCE", "INSTALL", "TEST", "CACHE", "VARIABLE"]
        has_scope = any(keyword in stmt.subCommandDict for keyword in scope_keywords)
        if not has_scope:
            raise CMakeArgumentError(
                "get_property() command requires a scope keyword (GLOBAL, DIRECTORY, TARGET, etc.)",
                cmd.span
            )
    elif isinstance(stmt, GetTargetPropertyStmt):
        if cmd.arg_count != 3:
            raise CMakeArgumentError(
                "get_target_property() requires exactly three arguments: variable, target, property",
                cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
            )

        out_var_name_arg = cmd.args[0]
        if not out_var_name_arg.try_set_token_type("variable_name"):
            raise CMakeArgumentError(
                "Output variable name must be a literal", cmd.args[0].span
            )
        stmt.out_var_name_expr = out_var_name_arg.expr

        target_name_arg = cmd.args[1]
        stmt.subCommandDict["TARGET"] = [target_name_arg]

        property_name_arg = cmd.args[2]
        stmt.property_name_expr = property_name_arg.expr.to_string()
        stmt.subCommandDict["PROPERTY"] = [property_name_arg]

    elif isinstance(stmt, AddCustomCommandStmt):
        key_words = {
            "OUTPUT",
            "COMMAND",
            "ARGS",
            "DEPENDS",
            "BYPRODUCTS",
            "WORKING_DIRECTORY",
            "COMMENT",
            "VERBATIM",
            "USES_TERMINAL",
            "TARGET",
            "PRE_BUILD",
            "POST_BUILD",
        }
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)

    elif isinstance(stmt, FindFileStmt):
        key_words = {
            "PATHS",
            "NAME",
            "PATH_SUFFIXES",    
        }
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)
    elif isinstance(stmt, SetTargetPropertyStmt):
        key_words = {
            "PROPERTIES",
            "TARGET",
            "VALUE",
            "RUNTIME_OUTPUT_DIRECTORY",
            "LIBRARY_OUTPUT_DIRECTORY",
            "ARCHIVE_OUTPUT_DIRECTORY",
            "INCLUDE_DIRECTORIES",
            "LINK_DIRECTORIES",
        }
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)

    elif isinstance(stmt, ConfigureFileStmt):
        key_words = {
            "NO_SOURCE_PERMISSIONS",
            "USE_SOURCE_PERMISSIONS",
            "FILE_PERMISSIONS",
            "COPYONLY",
            "ESCAPE_QUOTES",
            "NEWLINE_STYLE",
        }
        current_key = "default"
        stmt.subCommandDict[current_key] = []
        for arg in cmd.args:
            if arg.test_keyword(*key_words):
                current_key = arg.expr.to_string()
                if current_key not in stmt.subCommandDict:
                    stmt.subCommandDict[current_key] = []
            else:
                stmt.subCommandDict[current_key].append(arg)
    elif isinstance(stmt, StringStmt):
        if cmd.args[0].test_keyword("REPLACE"):
            if cmd.arg_count != 5:
                raise CMakeArgumentError(
                    "string(REPLACE) requires exactly four arguments: <search> <replace> <input> <output>",
                    cmd.span.with_inner_spans(Span(cmd.rparen_pos)),
                )
            subcommand_name = "REPLACE"
            stmt.subCommandDict[subcommand_name] = []
            stmt.subCommandDict[subcommand_name].append(cmd.args[1])
            stmt.subCommandDict[subcommand_name].append(cmd.args[2])
            stmt.out_var_name_expr = cmd.args[3].expr
            stmt.subCommandDict[subcommand_name].append(cmd.args[4])

    elif isinstance(stmt, GetFilenameComponentStmt):
        if cmd.arg_count == 3:
            stmt.out_var_name_expr = cmd.args[0].expr
            key_words = {
                "DIRECTORY",
                "NAME",
                "NAME_WE",
                "PATH",
            }
            if cmd.args[2].test_keyword(*key_words):
                current_key = cmd.args[2].expr.to_string()
                stmt.subCommandDict[current_key] = []
                stmt.subCommandDict[current_key].append(cmd.args[1])
    return stmt
