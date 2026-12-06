"""Solve type constraints and infer types across the control-flow graph."""

from cmakesonar.models import *
from cmakesonar.utils import *
from cmakesonar.common import typing
import re
import os
import time

DEBUG : bool = False

ANALYSIS_TIME_LIMIT_S : float = 150.0
MAX_ITERATIONS : int | None = None

def analyze_types(
    control_flow_graph: ControlFlowGraph,
    constraints_map: dict[ProgramNode, list[Constraint]],
    *,
    issues: dict[str, list[Issue]],
):
    context = _TypeAnalysisContext(control_flow_graph, constraints_map)

    changed = True
    _iteration_start_ts = time.time()
    _iteration_times = 1

    context.begin_iteration()
    for pnode in control_flow_graph.iter_dfs_pnodes():
        in_var_types = context.join_environments(pnode)

        context.enter_pnode(pnode, in_var_types)
        context.process_pnode()
        context.exit_pnode()

    while True:
        if context.worklist:
            _iteration_times += 1
            if DEBUG:
                print_styled(
                    "=" * 20 + " Type inference iteration started " + "=" * 20,
                    "bold",
                    "bright_magenta",
                )
                print()

            visit: set[ProgramNode] = set()

            for pnode in context.worklist:
                for succ in pnode.successors:
                    if succ not in visit:
                        visit.add(succ)

            context.begin_iteration()
            for pnode in visit:
                in_var_types = context.join_environments(pnode)

                context.enter_pnode(pnode, in_var_types)
                context.process_pnode()
                context.exit_pnode()

            if (
                time.time() - _iteration_start_ts > ANALYSIS_TIME_LIMIT_S
                or (
                    MAX_ITERATIONS is not None
                    and _iteration_times >= MAX_ITERATIONS
                )
            ):
                print("Break for time or iteration limit reached.")
                break
        else:
            break

    print(f"Total runtime {_iteration_times} and time {time.time() - _iteration_start_ts} seconds.")
    print()

    for path, _issues in context.issues.items():
        if path not in issues:
            issues[path] = []
        issues[path] += _issues

    if DEBUG:
        print_styled("=" * 80, "bright_magenta", "bold")
        print()
        print("Inference results:")
        print()
        sorted_pnodes = sorted(
            list(cn for cn in control_flow_graph.iter_dfs_pnodes() if not cn.is_pseudo),
            key=lambda cn: cn.cmd.index,
        )
        _sorted_pnodes = sorted_pnodes.copy()
        sorted_pnodes.clear()
        for pnode in _sorted_pnodes:
            sorted_pnodes.append(pnode)
            for succ in pnode.successors:
                if succ not in _sorted_pnodes and succ not in sorted_pnodes:
                    sorted_pnodes.append(succ)
        for pnode in sorted_pnodes:
            print(
                "Program node:",
                styled(pnode, "bright_yellow", "bold"),
            )
            in_var_types = context.in_var_types_map.get(pnode, {})
            out_var_types = context.out_var_types_map.get(pnode, {})
            print("In variable types:")
            for path, var in sorted(in_var_types.items(), key=lambda i: str(i[0])):
                for var_name, var_type in sorted(var.items(), key=lambda i: str(i[0])):
                    print(
                        f"  {styled(path, 'white')}: {styled(var_name, 'bright_blue')}: {styled(repr(var_type), 'bright_green')}"
                    )
            print()
        print("-" * 80)
        print()


class _TypeAnalysisContext:
    def __init__(
        self,
        control_flow_graph: ControlFlowGraph,
        constraints_map: dict[ProgramNode, list[Constraint]],
    ):
        self.control_flow_graph = control_flow_graph
        self.initial_constraints_map = constraints_map
        self.in_var_types_map: dict[ProgramNode, dict[str, dict[Variable, Type]]] = {}
        self.out_var_types_map: dict[ProgramNode, dict[str, dict[Variable, Type]]] = {}
        self.issues: dict[str, list[Issue]] = {}
        self.changed: bool = False
        self.constraints_map: dict[ProgramNode, list[Constraint]] = {}
        self.foreach_element_types: dict[ProgramNode, dict[GetListElem, Type]] = {}
        self.in_var_types: dict[str, dict[Variable, Type]] = {}
        self.out_var_types: dict[str, dict[Variable, Type]] = {}
        self.var_type_updates: dict[str, dict[Variable, Type]] = {}
        self._pnode = None
        self._cmd = None

        self.worklist : set[ProgramNode] = set()

        # Directory -> directories visible from it (itself plus ancestors).
        self._visible_scope_cache: dict[str, set[str]] = {}

    @property
    def pnode(self) -> ProgramNode:
        assert self._pnode
        return self._pnode

    @property
    def cmd(self) -> Command:
        assert self._cmd
        return self._cmd

    def begin_iteration(self):
        self.changed = False
        self.worklist.clear()

        self.constraints_map.clear()
        for cmd, constraints in self.initial_constraints_map.items():
            self.constraints_map[cmd] = constraints.copy()

    def enter_pnode(
        self, pnode: ProgramNode, in_var_types: dict[str, dict[Variable, Type]]
    ):
        self._pnode = pnode
        if not pnode.is_pseudo:
            self._cmd = pnode.cmd
        self.in_var_types = in_var_types
        self.out_var_types.clear()
        self.var_type_updates.clear()

        if DEBUG:
            print(
                "Processing program node:",
                styled(self.pnode, "bright_yellow", "bold"),
            )

        if self.in_var_types != self.in_var_types_map.get(self.pnode, {}):
            self.in_var_types_map[self.pnode] = self.in_var_types.copy()

    def exit_pnode(self):
        self.out_var_types = {}
        for path, var_map in self.in_var_types.items():
            self.out_var_types[path] = var_map.copy()
        for path, var_map in self.var_type_updates.items():
            if path not in self.out_var_types:
                self.out_var_types[path] = {}
            self.out_var_types[path].update(var_map)

        if self.out_var_types != self.out_var_types_map.get(self.pnode, {}):
            self.worklist.add(self.pnode)
            self.out_var_types_map[self.pnode] = self.out_var_types.copy()

        if DEBUG:
            print_styled("*** Program node processing finished ***", "dim")
            print("Out variable types:")
            for path, var in sorted(
                self.out_var_types.items(), key=lambda i: str(i[0])
            ):
                for var_name, var_type in sorted(var.items(), key=lambda i: str(i[0])):
                    print(
                        f"  {styled(path,'white')}: {styled(var_name, 'bright_blue')}: {styled(repr(var_type), 'bright_green')}"
                    )
            print()

    def emit_issue(self, issue: Issue):
        dir = self._pnode.stmt.dir if self._pnode else "default"
        if dir not in self.issues:
            self.issues[dir] = []
        self.issues[dir].append(issue)
        return issue

    def type_error(
        self,
        message: str = "",
        span: Span | None = None,
        *,
        inner_error: CMakeError | None = None,
    ):
        return CMakeTypeError(message, span or self.cmd.span, inner_error=inner_error)

    def emit_warning(
        self,
        message: str = "",
        span: Span | None = None,
        *,
        inner_warning: CMakeWarning | None = None,
    ):
        return self.emit_issue(
            CMakeWarning(message, span or self.cmd.span, inner_warning=inner_warning)
        )

    def emit_type_error(
        self,
        message: str = "",
        span: Span | None = None,
        *,
        inner_error: CMakeError | None = None,
    ):
        return self.emit_issue(
            self.type_error(message, span or self.cmd.span, inner_error=inner_error)
        )

    def add_constraint(
        self, constraint: Constraint, /, *, at: ProgramNode | None = None
    ):
        if at is None:
            at = self.pnode
        lst = self.constraints_map.setdefault(at, [])
        if constraint in lst:
            return
        insert_idx = 0
        for i, con in enumerate(lst):
            if isinstance(con, (PathConstraint, ExprTypeBound)):
                insert_idx = i
                break
            insert_idx = i + 1
        lst.insert(insert_idx, constraint)
        self.constraints_map[at] = lst
        self.changed = True

    def lookup_var_type(self, var_ref: VarRef, /, *, at: ProgramNode | None = None):
        path = at.stmt.dir if at else None
        if at is None:
            at = self.pnode
        l_pattern = r'.*(num|name|number|version|suffix|NAME|NUM|NUMBER|VERSION|SUFFIX).*'
        r_pattern = r'.*(num|name|number|version|prefix|NAME|NUM|NUMBER|VERSION|prefix).*'
        if isinstance(var_ref.name_expr, LiteralValue):
            var_name = var_ref.name_expr.value
            var = Variable(var_name)
            if (builtin_type := builtin_var_type(var_name)) is not None:
                return builtin_type
            if path:
                while True:
                    if var in self.in_var_types_map.get(at, {}).get(path, {}):
                        return special_string_handling(
                            var_name, self.in_var_types_map[at][path][var]
                        )
                    else:
                        parent = os.path.dirname(path)
                        if parent == path:
                            break
                        path = parent
            if re.match(l_pattern, var_name) or re.match(r_pattern, var_name):
                return PathLike(leading_slash_flag=FlagParam.ANY,trailing_slash_flag=FlagParam.ANY)

            return Any()
        else:
            return Any()

    def visible_scope_paths(self, pnode: ProgramNode) -> set[str]:
        dir = pnode.stmt.dir
        visible = self._visible_scope_cache.get(dir)
        if visible is None:
            visible = set()
            path = dir
            while True:
                visible.add(path)
                parent = os.path.dirname(path)
                if parent == path:
                    break
                path = parent
            self._visible_scope_cache[dir] = visible
        return visible

    def join_environments(self, pnode: ProgramNode):
        visible_scopes = self.visible_scope_paths(pnode)
        predecessors = pnode.predecessors

        if len(predecessors) == 1:
            pred_var_types = self.out_var_types_map.get(predecessors[0], {})
            if all(path in visible_scopes for path in pred_var_types):
                return dict(pred_var_types)
            return {
                path: var_types
                for path, var_types in pred_var_types.items()
                if path in visible_scopes
            }

        merged_pred_types: dict[str, dict[Variable, Type]] = {}
        for pred in predecessors:
            pred_var_types = self.out_var_types_map.get(pred, {})
            for path, pred_var_types_path in pred_var_types.items():
                if path not in visible_scopes:
                    continue
                merged_path = merged_pred_types.setdefault(path, {})
                for var, pred_type in pred_var_types_path.items():
                    merged_path[var] = Type.join(
                        merged_path.get(var, Bottom()), pred_type
                    )
        return merged_pred_types

    def update_out_var_type(self, var_ref: VarRef, type_: Type, path: str):
        if isinstance(var_ref.name_expr, LiteralValue):
            var = Variable(var_ref.name_expr.value)
        else:
            return

        if self.var_type_updates.get(path, {}).get(var, None) != type_:
            if (
                isinstance(type_, PathLike)
                and var in self.var_type_updates
                and isinstance(self.var_type_updates[path][var], Path)
            ):
                type_ = Path(
                    leading_slash_flag=type_.leading_slash_flag,
                    trailing_slash_flag=type_.trailing_slash_flag,
                )
            if path not in self.var_type_updates:
                self.var_type_updates[path] = {}
            self.var_type_updates[path][var] = type_

    def process_pnode(self):
        element_types = self.foreach_element_types.get(self.pnode)
        if element_types:
            for constraint, element_type in element_types.items():
                self.update_out_var_type(
                    constraint.elem_var_ref, element_type, self.pnode.stmt.dir
                )

        if DEBUG:
            print("In variable types:")
            for path, var in sorted(self.in_var_types.items(), key=lambda i: str(i[0])):
                for var_name, var_type in sorted(var.items(), key=lambda i: str(i[0])):
                    print(
                        f"  {styled(path,'white')}: {styled(var_name, 'bright_blue')}: {styled(repr(var_type), 'bright_green')}"
                    )

        outer_issues = self.issues.copy()

        self.changed = True

        while self.changed:
            if DEBUG:
                print_styled("*** Constraint processing iteration started ***", "dim")

            self.changed = False
            self.issues.clear()

            constraints = self.constraints_map.get(self.pnode, []).copy()

            for con in constraints:
                if DEBUG:
                    print(f"Processing constraint:\n  {styled(con, "cyan")}")

                if isinstance(con, VarTypeBound):
                    err_msg_fn = con.err_msg_fn or (
                        lambda found_type, required_type: f"Required type '{required_type}', found '{found_type}' : Type Mismatch"
                    )
                    existing_type = self.lookup_var_type(con.var_ref, at=self.pnode)
                    narrowed_type = existing_type.narrow(con.bound)

                    if not narrowed_type.is_compatible_with(con.bound):
                        self.emit_type_error(
                            err_msg_fn(existing_type, con.bound),
                            con.var_ref.name_expr.span,
                        )

                if isinstance(con, VarTypeAssign):
                    self.update_out_var_type(con.var_ref, con.type, self.pnode.stmt.dir)

                elif isinstance(con, VarAssign):
                    lval_original_type = self.lookup_var_type(con.lval, at=self.pnode)
                    rval_type = self.infer_expr_type(con.rval)

                    if (
                        isinstance(lval_original_type, Undef)
                        and con.rval.is_undefined_value
                    ):
                        span = con.lval.name_expr.span or self.cmd.span
                        self.emit_issue(
                            CMakeWarning(
                                f"Attempting to unset undefined variable '{con.lval.name_expr}'",
                                self.cmd.span.with_inner_spans(span),
                            )
                        )

                    if con.is_potential:
                        new_type = Type.join(lval_original_type, rval_type)
                    else:
                        new_type = rval_type

                    if isinstance(self.pnode.stmt, SetStmt) and self.pnode.stmt.parent_scope:
                        self.update_out_var_type(
                            con.lval, new_type, os.path.dirname(self.pnode.stmt.dir)
                        )
                    else:
                        self.add_constraint(VarTypeAssign(con.lval, new_type))

                elif isinstance(con, ExprTypeBound):
                    checked_type = self.infer_expr_type(
                        con.expr,
                        bound=con.bound,
                        allow_invalid_concat=con.allow_invalid_concat,
                    )

                    if (
                        isinstance(self.pnode.stmt, IfStmt)
                        and isinstance(con.bound, Path)
                        and isinstance(checked_type, Path)
                        and isinstance(con.expr, Argument)
                        and isinstance(con.expr.expr, VarExpansion)
                        and isinstance(con.expr.expr.var_name_expr, LiteralValue)
                    ):
                        var_ref = VarRef(con.expr.expr.var_name_expr)
                        original = self.lookup_var_type(var_ref, at=self.pnode)
                        if isinstance(original, PathLike):
                            narrowed = original.narrow(con.bound)
                            if isinstance(narrowed, Path):
                                self.update_out_var_type(var_ref, narrowed, self.pnode.stmt.dir)

                elif isinstance(con, ListAddElems):
                    list_type = self.infer_expr_type(
                        VarExpansion(con.list_var_ref.name_expr), bound=List()
                    )
                    elems_type = self.infer_expr_type(
                        con.elements_expr, bound=List(), allow_null_arg_list=True
                    )
                    if not isinstance(list_type, Bottom) and not isinstance(
                        elems_type, Bottom
                    ):
                        self.add_constraint(
                            VarTypeAssign(
                                con.list_var_ref,
                                List(
                                    Type.join(
                                        (
                                            list_type.element_type
                                            if isinstance(list_type, List)
                                            else Any()
                                        ),
                                        (
                                            elems_type.element_type
                                            if isinstance(elems_type, List)
                                            else Any()
                                        ),
                                    )
                                ),
                            )
                        )

                elif isinstance(con, GetListElem):
                    list_type = self.infer_expr_type(
                        con.list_expr,
                        bound=List(),
                        err_msg_fn=lambda found_type, required_type: f"Type '{found_type}' is not iterable : Type Mismatch",
                        allow_null_arg_list=True,
                    )
                    header = self.control_flow_graph.stmt_pnode_map[con.elem_assign_stmt]
                    element_types = self.foreach_element_types.setdefault(header, {})
                    if isinstance(list_type, Bottom):
                        if con in element_types:
                            del element_types[con]
                            self.worklist.add(self.pnode)
                    else:
                        elem_type = list_type.element_type if isinstance(list_type, List) else Any()
                        if element_types.get(con) != elem_type:
                            element_types[con] = elem_type
                            self.worklist.add(self.pnode)

                elif isinstance(con, VarRestore):
                    self.add_constraint(
                        VarTypeAssign(
                            con.var_ref,
                            self.lookup_var_type(
                                con.var_ref,
                                at=self.control_flow_graph.stmt_pnode_map[
                                    con.before_stmt
                                ],
                            ),
                        ),
                    )

                elif isinstance(con, VarConcat):
                    left_type = (
                        self.infer_expr_type(
                            con.left_concat,
                            bound=Top(),
                            err_msg_fn=lambda found_type, required_type: f"Type '{found_type}' is not concatenatable with type '{required_type}' : Type Mismatch",
                            allow_invalid_concat=True,
                        )
                        if con.left_concat
                        else None
                    )
                    right_type = (
                        self.infer_expr_type(
                            con.right_concat,
                            bound=Top(),
                            err_msg_fn=lambda found_type, required_type: f"Type '{found_type}' is not concatenatable with type '{required_type}' : Type Mismatch",
                            allow_invalid_concat=True,
                        )
                        if con.right_concat
                        else None
                    )
                    type_tmp = self.lookup_var_type(con.var_ref, at=self.pnode)
                    if (isinstance(left_type, List)
                        or isinstance(right_type, List)
                        or isinstance(type_tmp,List)
                        or (isinstance(type_tmp, Union) and type_tmp.hasList())):
                        pass
                    elif left_type or right_type:
                        listParam: list[FlagParam] = []
                        if isinstance(left_type, PathLike):
                            listParam.append(
                                FlagParam.negate(left_type.trailing_slash_flag)
                            )
                        else:
                            listParam.append(FlagParam.ANY)
                        if isinstance(right_type, PathLike):
                            listParam.append(
                                FlagParam.negate(right_type.leading_slash_flag)
                            )
                        else:
                            listParam.append(FlagParam.ANY)
                        mergeBound = PathLike.from_flags(listParam)
                        if isinstance(type_tmp, Undef | Any):
                            self.add_constraint(
                                VarTypeAssign(con.var_ref, mergeBound),
                            )
                        elif not isinstance(type_tmp, PathLike | Path):
                            self.add_constraint(
                                VarTypeBound(con.var_ref, mergeBound),
                            )
                elif isinstance(con, PathConstraint):
                    self.lift_to_PathType(con.path_var_ref, self.pnode.stmt.dir)
                elif isinstance(con, DeRefConstraint):
                    if isinstance(con.expr, Argument):
                        if con.need_deref == DeRefType.VAR:
                            if not isinstance(con.expr.expr, LiteralValue) and not isinstance(con.expr.expr, StringConcat):
                                if isinstance(con.expr.expr, VarExpansion) and isinstance(con.expr.expr.var_name_expr, LiteralValue):
                                    if not re.match(r'.*(name|NAME).*', con.expr.expr.var_name_expr.value):
                                        self.emit_type_error("Expr tend to be a not derefed variable : Type Mismatch", con.expr.span)
                                else:
                                    self.emit_type_error("Expr tend to be a not derefed variable : Type Mismatch", con.expr.span)
                if DEBUG:
                    print("Variable type updates:")
                    for path, var in sorted(
                        self.var_type_updates.items(), key=lambda i: str(i[0])
                    ):
                        for var_name, var_type in sorted(
                            var.items(), key=lambda i: str(i[0])
                        ):
                            print(
                                f"  {styled(path, 'white')}: {styled(var_name, 'bright_blue')}: {styled(repr(var_type), 'bright_green')}"
                            )

        for path, _issues in outer_issues.items():
            if path not in self.issues:
                self.issues[path] = []
            self.issues[path] += _issues

    def infer_expr_type(
        self,
        expr: Expression,
        *,
        bound: Type | None = None,
        err_msg_fn: typing.Callable[[Type, Type], str] | None = None,
        in_list: bool = False,
        allow_null_arg_list: bool = False,
        allow_invalid_concat: bool = False,
    ) -> Type:
        lcl : bool = False
        rcl : bool = False
        if bound is None:
            bound = Top()
        if err_msg_fn is None:
            err_msg_fn = (
                lambda found_type, required_type: f"Required type '{required_type.to_string(exact=True)}', found '{found_type.to_string(exact=True)}' : Type Mismatch"
            )

        result_type = bound

        if isinstance(expr, ErrorExpression):
            result_type = ErrorType()

        elif isinstance(expr, UnknownValue):
            result_type = expr.type

        elif isinstance(expr, UndefinedValue):
            result_type = Undef()

        elif isinstance(expr, LiteralValue):
            if expr.value == "":
                result_type = Empty()
            elif re.fullmatch(r"[0-9]+", expr.value):
                result_type = NumLike()
            elif expr.value in ("ON", "OFF", "TRUE", "FALSE"):
                result_type = BoolLike()
            elif re.fullmatch(r"/+", expr.value):
                result_type = PathLike(
                    leading_slash_flag=FlagParam.TRUE,
                    trailing_slash_flag=FlagParam.TRUE,
                )
            elif not re.fullmatch(r"/?([^/]+/)*[^/]+/?", expr.value):
                result_type = Text()
            else:
                leading_slash = expr.value.startswith("/") or expr.value.startswith("\\")
                trailing_slash = expr.value.endswith("/") or expr.value.endswith("\\")
                result_type = PathLike.from_flags(
                    (FlagParam.TRUE if b else FlagParam.FALSE)
                    for b in (leading_slash, trailing_slash)
                )
                if re.match(r'^[\._=\-":;,\s].*', expr.value):
                    result_type.leading_slash_flag = FlagParam.ANY
                if re.match(r'.*[\._=\-":;,\s]$', expr.value) or re.match(r'.*\-[a-zA-Z]$', expr.value):
                    result_type.trailing_slash_flag = FlagParam.ANY
            if re.match(r'^//.*', expr.value) or re.match(r'.*//$', expr.value):
                self.emit_type_error(
                    f"Redundant Slash in path construction'{expr.value}' : Invalid Operation",
                    expr.span,
                )
            if expr.value.startswith(" "):
                lcl = True
            if expr.value.endswith(" "):
                rcl = True

        elif isinstance(expr, VarExpansion):
            self.infer_expr_type(expr.var_name_expr, bound=Ref())

            var_ref = VarRef(expr.var_name_expr)
            var_type = self.lookup_var_type(var_ref, at=self.pnode)

            if isinstance(var_type, Undef):
                self.emit_warning(
                    f"Reference to undefined variable '{expr.var_name_expr}'",
                    (
                        expr.span.with_inner_spans(expr.var_name_expr.span)
                        if expr.span and expr.var_name_expr.span
                        else expr.var_name_expr.span or expr.span
                    ),
                )

            elif not isinstance(var_type, Top) and Undef().is_subtype_of(
                var_type
            ):
                self.emit_warning(
                    f"Reference to possibly undefined variable '{expr.var_name_expr}'",
                    (
                        expr.span.with_inner_spans(expr.var_name_expr.span)
                        if expr.span and expr.var_name_expr.span
                        else expr.var_name_expr.span or expr.span
                    ),
                )

            result_type = var_type

        elif isinstance(expr, StringConcat):
            operand_bound = Top()

            def get_string_concat_type(
                left_type: Type | None, right_type: Type
            ) -> Type:
                if left_type is None:
                    return right_type
                elif isinstance(left_type, ErrorType) or isinstance(
                    right_type, ErrorType
                ):
                    return ErrorType()
                elif isinstance(right_type, Union):
                    return Type.join(
                        *(
                            get_string_concat_type(left_type, t2)
                            for t2 in right_type.types
                        )
                    )
                elif isinstance(left_type, Union):
                    return Type.join(
                        *(
                            get_string_concat_type(t1, right_type)
                            for t1 in left_type.types
                        )
                    )
                elif isinstance(left_type, Bottom) or isinstance(
                    right_type, Bottom
                ):
                    return Bottom()
                elif isinstance(left_type, Empty):
                    return right_type
                elif isinstance(right_type, Empty):
                    return left_type
                elif isinstance(left_type, List) and isinstance(left_type.element_type, Bottom):
                    return right_type
                elif isinstance(right_type, List) and isinstance(right_type.element_type, Bottom):
                    return left_type
                elif isinstance(left_type, List) and isinstance(right_type, PathLike) and right_type.lcl:
                    return left_type
                elif isinstance(right_type, List) and isinstance(left_type, PathLike) and left_type.rcl:
                    return right_type
                elif (
                    (isinstance(left_type, Path) and 
                    (left_type.trailing_slash_flag == FlagParam.UNION or left_type.leading_slash_flag == FlagParam.UNION))
                    or 
                    (isinstance(right_type, Path) and
                    (right_type.leading_slash_flag == FlagParam.UNION or right_type.trailing_slash_flag == FlagParam.UNION))
                    ):
                        self.emit_type_error(
                                "Path construction error in certain configuration (Union) : Invalid Operation", expr.span
                            )
                        return Path()
                elif (
                    isinstance(left_type, PathLike | Path | Any)
                    and isinstance(right_type, Path)
                    and right_type.absolute_flag == FlagParam.TRUE
                ):
                    if isinstance(left_type,Any) or isinstance(left_type, PathLike | Path) and left_type.trailing_slash_flag != FlagParam.ANY:
                        pass
                    if (isinstance(left_type, PathLike) or isinstance(left_type,Path)) and left_type.trailing_slash_flag == FlagParam.TRUE and not allow_invalid_concat:   
                        self.emit_type_error(
                            "Path construction error in certain configuration (Union) : Invalid Operation", expr.span
                        ) 
                    if isinstance(left_type, Path):
                        return Path(
                            absolute_flag=left_type.absolute_flag,
                            relative_flag=left_type.relative_flag,
                            trailing_slash_flag=(
                                FlagParam.ANY
                                if isinstance(right_type, Any)
                                else right_type.trailing_slash_flag
                            ),
                            leading_slash_flag=left_type.leading_slash_flag,
                        )
                    elif isinstance(right_type, Path):
                        return Path(
                            leading_slash_flag=(
                                FlagParam.ANY
                                if isinstance(left_type, Any)
                                else left_type.leading_slash_flag
                            ),
                            trailing_slash_flag=right_type.trailing_slash_flag,
                        )
                    else:
                        return PathLike(
                            leading_slash_flag=(
                                None
                                if isinstance(left_type, Any)
                                else left_type.leading_slash_flag
                            ),
                            trailing_slash_flag=right_type.trailing_slash_flag,
                        )
                elif (
                    isinstance(left_type, PathLike | Path | Any)
                    and isinstance(right_type, PathLike | Path | Any)
                    and (
                        isinstance(left_type, Path)
                        or isinstance(right_type, Path)
                    )
                ):
                    if (
                        not allow_invalid_concat
                        and isinstance(left_type, PathLike | Path)
                        and isinstance(right_type, PathLike | Path)
                    ):
                        missing_slash, redundant_slash = concat_conflicts(
                            left_type.trailing_slash_flag,
                            right_type.leading_slash_flag,
                        )
                        if missing_slash and (
                            isinstance(left_type, Path) or isinstance(right_type, Path)
                        ):
                            self.emit_type_error(
                                "Missing slash between path prefix and relative path : Invalid Operation",
                                expr.span,
                            )
                        if redundant_slash:
                            self.emit_type_error(
                                "Redundant slash in path construction : Invalid Operation", expr.span
                            )
                    if isinstance(left_type, Path):
                        return Path(
                            absolute_flag=left_type.absolute_flag,
                            relative_flag=left_type.relative_flag,
                            leading_slash_flag=left_type.leading_slash_flag,
                            trailing_slash_flag=(
                                FlagParam.ANY
                                if isinstance(right_type, Any)
                                else right_type.trailing_slash_flag
                            ),
                        )
                    else:
                        return Path(
                            leading_slash_flag=(
                                FlagParam.ANY
                                if isinstance(left_type, Any)
                                else left_type.leading_slash_flag
                            ),
                            trailing_slash_flag=(
                                FlagParam.ANY
                                if isinstance(right_type, Any)
                                else right_type.trailing_slash_flag
                            ),
                        )
                elif (
                    isinstance(left_type, Text | Num | NumLike | Bool | BoolLike)
                    and isinstance(right_type, Text | Num | NumLike | Bool | BoolLike)
                ):
                    if (
                        isinstance(left_type, Num | NumLike)
                        and isinstance(right_type, Num | NumLike)
                    ):
                        return NumLike()
                    return Text()
                elif isinstance(left_type, PathLike | Any) and isinstance(
                    right_type, PathLike | Any
                ):
                    if isinstance(left_type, Any):
                        left_type = PathLike()
                    if isinstance(right_type, Any):
                        right_type = PathLike()
                    conflicts = concat_conflicts(
                        left_type.trailing_slash_flag, right_type.leading_slash_flag
                    )
                    if any(conflicts):
                        return Text()
                    return PathLike(
                        leading_slash_flag=left_type.leading_slash_flag,
                        trailing_slash_flag=right_type.trailing_slash_flag,
                    )
                elif isinstance(left_type, Num | NumLike | Bool | BoolLike) or isinstance(
                    right_type, Num | NumLike | Bool | BoolLike
                ):
                    return get_string_concat_type(
                        left_type
                        if isinstance(left_type, PathLike | Any)
                        else PathLike(),
                        right_type
                        if isinstance(right_type, PathLike | Any)
                        else PathLike(),
                    )
                else:
                    if allow_invalid_concat:
                        return PathLike()
                    else:
                        self.emit_type_error(
                            f"Type '{left_type}' is not concatenatable with type '{right_type}' : Type Mismatch",
                            expr.span,
                        )
                        return ErrorType()

            result_type = None

            for operand in expr.operands:
                operand_type = self.infer_expr_type(
                    operand,
                    bound=operand_bound,
                    err_msg_fn=lambda found_type, required_type: f"Invalid type '{found_type}' in concatenation : Type Mismatch",
                    allow_invalid_concat=allow_invalid_concat,
                )

                result_type = get_string_concat_type(result_type, operand_type)

            assert result_type is not None

        elif isinstance(expr, ExprList) and expr.elements == []:
            result_type = PathLike(leading_slash_flag=FlagParam.ANY,trailing_slash_flag=FlagParam.ANY )

        elif isinstance(expr, ExprList):
            if all(isinstance(element, LiteralValue) and element.value == '' for element in expr.elements):
                result_type = PathLike(leading_slash_flag=FlagParam.ANY, trailing_slash_flag=FlagParam.ANY)
                elem_bound = Top()
            else:   
                list_bound = Type.meet(bound, List())
                if isinstance(list_bound, Bottom):
                    list_bound = List()
                elem_bound = (
                    list_bound.element_type
                    if isinstance(list_bound, List)
                    else Top()
                )

            result_elem_type = None

            for element in expr.elements:
                elem_type = self.infer_expr_type(
                    element,
                    bound=elem_bound,
                    in_list=True,
                    allow_invalid_concat=allow_invalid_concat,
                )
                if result_elem_type is None:
                    result_elem_type = elem_type
                elif isinstance(elem_type, Bottom):
                    result_elem_type = Bottom()
                    break
                elif isinstance(result_elem_type, NullArgType):
                    result_elem_type = elem_type
                elif isinstance(elem_type, NullArgType):
                    pass
                else:
                    result_elem_type = Type.join(result_elem_type, elem_type)

            if result_elem_type is None:
                result_elem_type = Bottom()
            if allow_null_arg_list and isinstance(result_elem_type, NullArgType):
                result_elem_type = Bottom()
            result_type = List(result_elem_type)

        elif isinstance(expr, Argument):

            def subtract_empty_type_from(type_: Type, /) -> Type:
                if isinstance(type_, Union):
                    if all(isinstance(t, Empty) for t in type_.types):
                        return NullArgType()
                    else:
                        return Type.join(
                            *(
                                subtract_empty_type_from(t)
                                for t in type_.types
                                if not isinstance(t, Empty)
                            )
                        )
                elif isinstance(type_, Empty):
                    return NullArgType()
                else:
                    return type_

            result_type = self.infer_expr_type(
                expr.expr, bound=bound, allow_invalid_concat=allow_invalid_concat
            )

            if not expr.quoted or (in_list and expr.should_store):
                result_type = elem(result_type)

                if not expr.quoted:
                    result_type = subtract_empty_type_from(result_type)

        elif isinstance(expr, ListConcat):

            def get_list_concat_type(left_type: Type | None, right_type: Type) -> Type:
                if left_type is not None:
                    left_type = Type.try_convert(left_type, List()) or left_type
                right_type = Type.try_convert(right_type, List()) or right_type
                if isinstance(right_type, Union):
                    return Type.join(
                        *(
                            get_list_concat_type(left_type, t2)
                            for t2 in right_type.types
                        )
                    )
                elif isinstance(left_type, Union):
                    return Type.join(
                        *(
                            get_list_concat_type(t1, right_type)
                            for t1 in left_type.types
                        )
                    )
                elif isinstance(left_type, Bottom) or isinstance(
                    right_type, Bottom
                ):
                    return Bottom()
                elif isinstance(left_type, List) and isinstance(
                    right_type, List
                ):
                    return List(
                        Type.join(left_type.element_type, right_type.element_type)
                    )
                elif isinstance(left_type, List):
                    return List(Type.join(left_type.element_type, right_type))
                elif left_type is None and isinstance(right_type, List):
                    return right_type
                elif left_type is None:
                    return List(right_type)
                elif isinstance(right_type, List):
                    return List(Type.join(left_type, right_type.element_type))
                else:
                    return List(Type.join(left_type, right_type))

            result_type = None

            for operand in expr.operands:
                operand_type = self.infer_expr_type(
                    operand, allow_invalid_concat=allow_invalid_concat
                )
                if expr.omit_empty_operands and isinstance(operand_type, Empty):
                    continue

                result_type = get_list_concat_type(result_type, operand_type)

            if isinstance(result_type, List) and isinstance(result_type.element_type, Bottom):
                result_type = PathLike()
            if result_type is None:
                result_type = PathLike()

        else:
            assert False, f"Unhandled expression type: {type(expr)}"

        if not isinstance(result_type, ErrorType):
            if not result_type.is_compatible_with(bound):
                self.emit_type_error(err_msg_fn(result_type, bound), expr.span)
                result_type = ErrorType()

            if (
                not in_list
                and not allow_null_arg_list
                and not isinstance(result_type, Top)
                and (
                    (
                        not isinstance(result_type, Top)
                        and NullArgType().is_subtype_of(result_type)
                    )
                    or (
                        not List(Top()).is_subtype_of(result_type)
                        and List(NullArgType()).is_subtype_of(result_type)
                    )
                )
            ):
                self.emit_warning(
                    f"Possible null argument list after expansion",
                    span=expr.span,
                )
                result_type = ErrorType()

        if not isinstance(result_type, ErrorType):
            result_type = result_type.try_convert(bound)
            assert result_type is not None, "Conversion should succeed"

        result_type = result_type.substituted(
            lambda t: isinstance(t, Top | ErrorType), lambda t: Any()
        )
        if isinstance(result_type, PathLike) and (lcl or rcl):
            result_type.lcl = lcl
            result_type.rcl = rcl
            lcl = False
            rcl = False
        return result_type

    def lift_to_PathType(self, var_ref: VarRef, path: str):
        var_type = Undef()
        if isinstance(var_ref.name_expr, LiteralValue):
            var = Variable(var_ref.name_expr.value)
            if path in self.var_type_updates and var in self.var_type_updates[path]:
                var_type = self.var_type_updates[path][var]
            else:
                var_type = self.lookup_var_type(var_ref, at=self.pnode)
        if isinstance(var_type, Any):
            self.update_out_var_type(var_ref, Path(leading_slash_flag=FlagParam.ANY,trailing_slash_flag=FlagParam.ANY), path)
        elif (
            isinstance(var_type, Union)
            or isinstance(var_type, List)
            or isinstance(var_type, PathLike)
        ):
            self.update_out_var_type(
                var_ref,
                var_type.substituted(
                    lambda t: isinstance(t, PathLike),
                    lambda t: Path(
                        leading_slash_flag=t.leading_slash_flag,
                        trailing_slash_flag=t.trailing_slash_flag,
                    ),
                ),
                path,
            )
