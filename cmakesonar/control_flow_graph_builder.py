"""Build the control-flow graph for a CMake abstract syntax tree."""

from cmakesonar.models import *

def build_control_flow_graph(
    root_block: BlockStmt, *, issues: dict[str, list[Issue]], root_dir: str
):
    control_flow_graph = _construct_control_flow_graph(
        root_block, issues=issues, root_dir=root_dir
    )

    _ = _check_reachability(control_flow_graph, issues=issues)

    return control_flow_graph


def _construct_control_flow_graph(
    root_block: BlockStmt, *, issues: dict[str, list[Issue]], root_dir: str
):
    class Loop:
        def __init__(
            self,
            header_bb: BasicBlock,
            end_bb: BasicBlock,
            outer_loop: "Loop | None" = None,
        ):
            self.header_bb = header_bb
            self.end_bb = end_bb
            self.outer_loop = outer_loop

    def insert_stmt(stmt: Statement, /):
        current_bb.add_stmt(stmt)

    def get_unique_bb_label(from_label: str | None = None):
        if from_label is None:
            from_label = ""
        unique_label = from_label
        if from_label and from_label not in bb_labels:
            bb_labels.add(from_label)
            return from_label
        i = 1
        while (unique_label := from_label + "." + str(i)) in bb_labels:
            i += 1
        bb_labels.add(unique_label)
        return unique_label

    def new_bb(label: str | None = None):
        bb = BasicBlock(get_unique_bb_label(label))
        basic_blocks.append(bb)
        return bb

    def enter_bb(bb: BasicBlock, /):
        nonlocal current_bb
        current_bb = bb

    def branch_to_bb(target_bb: BasicBlock, /):
        edge = ControlFlowEdge(current_bb, target_bb)
        edge.add_to_graph()
        return edge

    def enter_loop(header_bb: BasicBlock, end_bb: BasicBlock):
        nonlocal current_loop
        current_loop = Loop(header_bb, end_bb, current_loop)

    def exit_loop():
        nonlocal current_loop
        assert current_loop is not None, "No current loop"
        current_loop = current_loop.outer_loop

    def handle_block(block: BlockStmt):
        for stmt in block.statements:
            try:
                if isinstance(stmt, IfStmt):
                    handle_if_stmt(stmt)
                elif isinstance(stmt, WhileStmt):
                    handle_while_stmt(stmt)
                elif isinstance(stmt, ForeachStmt):
                    handle_foreach_stmt(stmt)
                elif isinstance(stmt, BreakStmt):
                    if not current_loop:
                        raise CMakeStructureError(
                            "'break' command not inside a loop", stmt.cmd.span
                        )
                    branch_to_bb(current_loop.end_bb)
                elif isinstance(stmt, ContinueStmt):
                    if not current_loop:
                        raise CMakeStructureError(
                            "'continue' command not inside a loop", stmt.cmd.span
                        )
                    branch_to_bb(current_loop.header_bb).add_to_graph()
                elif isinstance(stmt, (MacroStmt,)):
                    pass
                else:
                    insert_stmt(stmt)
            except CMakeError as err:
                if stmt.dir not in issues:
                    issues[stmt.dir] = []
                issues[stmt.dir].append(err)

    def handle_if_stmt(if_stmt: IfStmt):
        last_cond_bb = current_bb
        if_label = get_unique_bb_label("if")
        then_bb = new_bb(f"{if_label}.then")
        end_bb = new_bb(f"{if_label}.end")
        insert_stmt(if_stmt)
        branch_to_bb(then_bb)
        enter_bb(then_bb)
        handle_block(if_stmt.then_body)
        branch_to_bb(end_bb)
        for elseif_branch in if_stmt.elseif_branches:
            elseif_cond_bb = new_bb(f"{if_label}.elseif")
            enter_bb(last_cond_bb)
            last_cond_bb = elseif_cond_bb
            branch_to_bb(elseif_cond_bb)
            enter_bb(elseif_cond_bb)
            insert_stmt(elseif_branch)
            elseif_then_bb = new_bb(f"{if_label}.elseif.then")
            branch_to_bb(elseif_then_bb)
            enter_bb(elseif_then_bb)
            handle_block(elseif_branch.body)
            branch_to_bb(end_bb)
        if if_stmt.else_body:
            else_bb = new_bb(f"{if_label}.else")
            enter_bb(last_cond_bb)
            branch_to_bb(else_bb)
            enter_bb(else_bb)
            last_cond_bb = None
            handle_block(if_stmt.else_body)
            branch_to_bb(end_bb)
        if last_cond_bb:
            enter_bb(last_cond_bb)
            branch_to_bb(end_bb)
        enter_bb(end_bb)

    def handle_while_stmt(while_stmt: WhileStmt):
        while_label = get_unique_bb_label("while")
        preheader_bb = new_bb(f"{while_label}.preheader")
        header_bb = new_bb(f"{while_label}.header")
        body_bb = new_bb(f"{while_label}.body")
        end_bb = new_bb(f"{while_label}.end")
        branch_to_bb(preheader_bb)
        enter_bb(preheader_bb)
        insert_stmt(while_stmt)
        branch_to_bb(end_bb)
        branch_to_bb(header_bb)
        enter_bb(header_bb)
        header_stmt = PseudoStmt(header_bb.label, while_stmt.dir)
        while_stmt.header_stmt = header_stmt
        insert_stmt(header_stmt)
        branch_to_bb(body_bb)
        branch_to_bb(end_bb)
        enter_bb(body_bb)
        enter_loop(header_bb, end_bb)
        handle_block(while_stmt.body)
        branch_to_bb(header_bb)
        exit_loop()
        enter_bb(end_bb)

    def handle_foreach_stmt(foreach_stmt: ForeachStmt):
        foreach_label = get_unique_bb_label("foreach")
        preheader_bb = new_bb(f"{foreach_label}.preheader")
        header_bb = new_bb(f"{foreach_label}.header")
        body_bb = new_bb(f"{foreach_label}.body")
        end_bb = new_bb(f"{foreach_label}.end")
        branch_to_bb(preheader_bb)
        enter_bb(preheader_bb)
        insert_stmt(foreach_stmt)
        branch_to_bb(end_bb)
        branch_to_bb(header_bb)
        enter_bb(header_bb)
        header_stmt = PseudoStmt(header_bb.label, foreach_stmt.dir)
        foreach_stmt.header_stmt = header_stmt
        insert_stmt(header_stmt)
        branch_to_bb(body_bb)
        branch_to_bb(end_bb)
        enter_bb(body_bb)
        enter_loop(header_bb, end_bb)
        handle_block(foreach_stmt.body)
        branch_to_bb(header_bb)
        exit_loop()
        enter_bb(end_bb)

    bb_labels: set[str] = set()
    basic_blocks: list[BasicBlock] = []

    entry_bb = new_bb("entry")
    exit_bb = new_bb("exit")

    current_bb: BasicBlock = entry_bb
    current_loop: Loop | None = None

    enter_bb(entry_bb)

    insert_stmt(PseudoStmt("entry", root_dir))

    handle_block(root_block)

    branch_to_bb(exit_bb)

    enter_bb(exit_bb)

    insert_stmt(PseudoStmt("exit", root_dir))

    return ControlFlowGraph(
        basic_blocks=basic_blocks, entry_bb=entry_bb, exit_bb=exit_bb
    )


def _check_reachability(
    control_flow_graph: ControlFlowGraph, *, issues: dict[str, list[Issue]]
):
    reachable_commands = set(
        cn.cmd for cn in control_flow_graph.iter_dfs_pnodes() if not cn.is_pseudo
    )
    for bb in control_flow_graph.basic_blocks:
        for cmd in bb.iter_commands():
            if cmd not in reachable_commands:
                dir = cmd.dir if cmd else "default"
                if dir not in issues:
                    issues[dir] = []
                issues[dir].append(CMakeWarning("Unreachable code", cmd.span))

    return None
