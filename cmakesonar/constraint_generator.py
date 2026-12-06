"""Generate type constraints for commands in the control-flow graph."""

from cmakesonar.models import *
from cmakesonar.common import typing

def generate_constraints(
    control_flow_graph: ControlFlowGraph, *, issues: dict[str, list[Issue]]
):
    constraints_map: dict[ProgramNode, list[Constraint]] = {}

    def contains_path_keyword(s):
        keywords = [
            'DIR', 'PATH', 'FOLDER', 'SOURCE', 'SRC', 
            'HEADER', 'DEST', 'FILE', 'ROOT', 'SCRIPT', 
            'INCLUDE', 'INC'
        ]
        pattern = r'(?:' + '|'.join(re.escape(k) + r's?' for k in keywords) + r')'
        return bool(re.search(pattern, s, re.IGNORECASE))

    ArgumentTypeBound.initialize_type_bound()
    ArgumentTypeBound.initialize_need_deref()

    for pnode in control_flow_graph.iter_dfs_pnodes():
        stmt = pnode.stmt

        if stmt.error:
            continue

        try:

            def add_constraint(constraint: Constraint, /):
                if constraint not in constraints_map.setdefault(pnode, []):
                    constraints_map[pnode].append(constraint)

            def add_concat_constraint(expr: Expression):
                if isinstance(expr, StringConcat):
                    for i in range(len(expr.operands) - 1):
                        ex = expr.operands[i]
                        if isinstance(ex, VarExpansion):
                            add_constraint(
                                VarConcat(
                                    VarRef(expr.operands[i].var_name_expr),
                                    left_concat=(
                                        expr.operands[i - 1] if i > 0 else None
                                    ),
                                    right_concat=(
                                        expr.operands[i + 1]
                                        if i + 1 < len(expr.operands)
                                        else None
                                    ),
                                )
                            )

                            if contains_path_keyword(ex.var_name_expr.to_string()):
                                add_constraint(PathConstraint(VarRef(ex.var_name_expr))) 
                elif isinstance(expr, ListConcat):
                    for operand in expr.operands:
                        add_concat_constraint(operand)
                elif isinstance(expr, Argument):
                    add_concat_constraint(expr.expr)

            if isinstance(stmt, MacroStmt):
                for param_name_expr in stmt.param_name_exprs:
                    add_constraint(
                        VarTypeAssign(VarRef(name_expr=param_name_expr), Any())
                    )

            elif isinstance(stmt, ForeachStmt):
                assert len(stmt.loop_var_names) == len(stmt.loop_list_exprs)
                for loop_var_name, loop_list_expr in zip(
                    stmt.loop_var_names, stmt.loop_list_exprs
                ):
                    add_constraint(
                        GetListElem(
                            VarRef(loop_var_name),
                            loop_list_expr,
                            stmt.header_stmt,
                        )
                    )

            elif isinstance(stmt, EndStmt):
                if isinstance(stmt.stmt, ForeachStmt) and not stmt.stmt.error:
                    for loop_var_name in stmt.stmt.loop_var_names:
                        add_constraint(VarRestore(VarRef(loop_var_name), stmt.stmt))

            elif isinstance(stmt, SetStmt):
                add_constraint(VarAssign(VarRef(stmt.lval_name_expr), stmt.rval))

                if contains_path_keyword(stmt.lval_name_expr.to_string()):
                    add_constraint(PathConstraint(VarRef(stmt.lval_name_expr)))

                if isinstance(stmt.rval, Argument):
                    add_concat_constraint(stmt.rval.expr)

            elif isinstance(stmt, IfStmt):
                for cond_arg in stmt.subCommandDict.get("default", []):
                    if isinstance(cond_arg, Argument):
                        add_constraint(ExprTypeBound(cond_arg.expr, Bool()))

                if "DEFINED" in stmt.subCommandDict:
                    if isinstance(stmt.subCommandDict["DEFINED"][0], Argument):
                        if isinstance(stmt.subCommandDict["DEFINED"][0].expr, VarExpansion):
                            add_constraint(
                                VarTypeAssign(
                                    VarRef(stmt.subCommandDict["DEFINED"][0].expr.var_name_expr),
                                    Ref(PathLike()),
                                )
                            )

            elif isinstance(stmt, ListStmt):
                if stmt.subcommand == "APPEND":
                    add_constraint(
                        ListAddElems(
                            VarRef(stmt.list_name_expr),
                            stmt.append_arg_list,
                        )
                    )
                elif stmt.subcommand == "FIND":
                    add_constraint(
                        VarTypeAssign(VarRef(stmt.out_var_name_expr), Num())
                    )

            elif isinstance(stmt, MathStmt):
                add_constraint(VarTypeAssign(VarRef(stmt.out_var_name_expr), Num()))

            elif isinstance(stmt, FileStmt):
                if stmt.subcommand in ("GLOB", "GLOB_RECURSE"):
                    if "RELATIVE" not in stmt.subCommandDict:
                        add_constraint(
                            VarTypeAssign(
                                VarRef(stmt.out_var_name_expr),
                                List(
                                    Path(
                                        leading_slash_flag=FlagParam.TRUE,
                                        trailing_slash_flag=FlagParam.FALSE,
                                        absolute_flag=FlagParam.TRUE,
                                        relative_flag=FlagParam.FALSE,
                                    )
                                ),
                            )
                        )
                    else:
                        add_constraint(
                            VarTypeAssign(
                                VarRef(stmt.out_var_name_expr),
                                List(
                                    Path(
                                        leading_slash_flag=FlagParam.FALSE,
                                        trailing_slash_flag=FlagParam.FALSE,
                                        absolute_flag=FlagParam.FALSE,
                                        relative_flag=FlagParam.TRUE,
                                    )
                                ),
                            )
                        )
                elif stmt.subcommand in ("REAL_PATH", "TO_CMAKE_PATH", "TO_NATIVE_PATH"):
                    add_constraint(
                        VarTypeAssign(
                            VarRef(stmt.out_var_name_expr),
                            Path(
                                leading_slash_flag=FlagParam.FALSE,
                                trailing_slash_flag=FlagParam.FALSE,
                                absolute_flag=FlagParam.TRUE,
                                relative_flag=FlagParam.FALSE,
                            )
                        )
                    )
                elif stmt.subcommand == "RELATIVE_PATH":
                    add_constraint(
                        VarTypeAssign(
                            VarRef(stmt.out_var_name_expr),
                            Path(
                                leading_slash_flag=FlagParam.FALSE,
                                trailing_slash_flag=FlagParam.FALSE,
                                absolute_flag=FlagParam.FALSE,
                                relative_flag=FlagParam.TRUE,
                            )
                        )
                    ) 

            elif isinstance(stmt, MessageStmt):
                for value in stmt.values:
                    add_constraint(
                        ExprTypeBound(value, Top(), allow_invalid_concat=True)
                    )
            elif isinstance(stmt, GetFilenameComponentStmt):
                pass
            elif isinstance(stmt, AuxSourceStmt):
                add_constraint(
                    VarTypeAssign(
                        VarRef(stmt.lval_name_expr),
                        List(
                            Path(
                                leading_slash_flag=FlagParam.FALSE,
                                trailing_slash_flag=FlagParam.FALSE,
                                absolute_flag=FlagParam.FALSE,
                                relative_flag=FlagParam.TRUE,
                            )
                        ),
                    )
                )

            if hasattr(stmt, "subCommandDict"):
                for subCommand, args in stmt.subCommandDict.items():
                    if ArgumentTypeBound.has_type_bound(stmt.cmd.name, subCommand):
                        bound = ArgumentTypeBound.getBound(stmt.cmd.name, subCommand)
                        for arg in args:
                            add_constraint(
                                ExprTypeBound(arg, bound, allow_invalid_concat=False)
                            )
                            add_concat_constraint(arg)
                for subCommand, args in stmt.subCommandDict.items():
                    if ArgumentTypeBound.has_need_deref(stmt.cmd.name, subCommand):
                        for arg in args:
                            add_constraint(
                                DeRefConstraint(
                                    arg,
                                    ArgumentTypeBound.need_deref[stmt.cmd.name][subCommand],
                                )
                            )

        except CMakeError as err:
            if stmt.dir not in issues:
                issues[stmt.dir] = []
            issues[stmt.dir].append(err)

    return constraints_map
