"""Define control-flow graphs, basic blocks, program nodes, and edges."""

from .ast import *
from cmakesonar.common import typing
from abc import ABC as AbstractBaseClass, abstractmethod

class ControlFlowGraph:
    def __init__(
        self,
        *,
        basic_blocks: list["BasicBlock"],
        entry_bb: "BasicBlock",
        exit_bb: "BasicBlock",
    ):
        self.basic_blocks = basic_blocks.copy()
        self.entry_bb = entry_bb
        self.exit_bb = exit_bb
        self.stmt_pnode_map: dict[Statement, ProgramNode] = {}

        for bb in self.iter_dfs_basic_blocks():
            if bb.program_nodes:
                pred_pnodes: set[ProgramNode] = set()

                def collect_pred_pnodes(bb: BasicBlock):
                    for pred in bb.predecessors:
                        if pred.program_nodes:
                            pred_pnodes.add(pred.program_nodes[-1])
                        else:
                            collect_pred_pnodes(pred)

                collect_pred_pnodes(bb)

                for pred_pnode in pred_pnodes:
                    edge = ControlFlowEdge(pred_pnode, bb.program_nodes[0])
                    edge.add_to_graph()

            prev_pnode = None
            for pnode in bb.program_nodes:
                if prev_pnode:
                    edge = ControlFlowEdge(prev_pnode, pnode)
                    edge.add_to_graph()
                prev_pnode = pnode

            for pnode in bb.program_nodes:
                self.stmt_pnode_map[pnode.stmt] = pnode

    @property
    def entry_pnode(self):
        assert (
            self.entry_bb.program_nodes
        ), "Entry pnode accessed before graph is properly built"
        return self.entry_bb.program_nodes[0]

    @property
    def exit_pnode(self):
        assert (
            self.exit_bb.program_nodes
        ), "Exit pnode accessed before graph is properly built"
        return self.exit_bb.program_nodes[-1]

    def __repr__(self):
        basic_blocks_str = (
            "[\n        "
            + ",\n        ".join(
                "\n        ".join(repr(bb).split("\n")) for bb in self.basic_blocks
            )
            + "\n    ]"
        )
        return f"ControlFlowGraph(\n    entry_bb={repr(self.entry_bb.label)},\n    exit_bb={repr(self.exit_bb.label)},\n    basic_blocks={basic_blocks_str}\n)"

        yield from iter_dfs(self.entry_bb)

    def iter_dfs_basic_blocks(self):
        visited: set[BasicBlock] = set()
        stack: list[BasicBlock] = [self.entry_bb]

        while stack:
            bb = stack.pop()
            if bb in visited:
                continue
            visited.add(bb)
            yield bb

            for succ in reversed(bb.successors):
                if succ not in visited:
                    stack.append(succ)

    def iter_dfs_pnodes(self):
        for bb in self.iter_dfs_basic_blocks():
            yield from bb.program_nodes

NodeT = typing.TypeVar("NodeT", bound="ControlFlowNode")

class ControlFlowNode(AbstractBaseClass, typing.Generic[NodeT]):
    def __init__(
        self,
        *,
        in_edges: list["ControlFlowEdge[NodeT]"] | None = None,
        out_edges: list["ControlFlowEdge[NodeT]"] | None = None,
    ):
        self.in_edges = (in_edges or []).copy()
        self.out_edges = (out_edges or []).copy()

    @property
    def predecessors(self):
        return [e.src for e in self.in_edges]

    @property
    def successors(self):
        return [e.dest for e in self.out_edges]

    @property
    def predecessor_count(self):
        return len(self.in_edges)

    @property
    def successor_count(self):
        return len(self.out_edges)

    @property
    def has_predecessor(self):
        return self.predecessor_count > 0

    @property
    def has_successor(self):
        return self.successor_count > 0


class ControlFlowEdge(typing.Generic[NodeT]):
    def __init__(self, src: NodeT, dest: NodeT):
        self.src = src
        self.dest = dest

    def __eq__(self, other):
        return self.src == other.src and self.dest == other.dest

    def add_to_graph(self):
        self.src.out_edges.append(self)
        self.dest.in_edges.append(self)


class BasicBlock(ControlFlowNode["BasicBlock"]):
    def __init__(self, label: str):
        super().__init__()
        self.label = label
        self.program_nodes: list[ProgramNode] = []

    def __repr__(self):
        pnodes_str = (
            "[\n        "
            + ",\n        ".join(repr(pn) for pn in self.program_nodes)
            + "\n    ]"
            if self.program_nodes
            else "[]"
        )
        predecessors_str = repr([p.label for p in self.predecessors])
        successors_str = repr([s.label for s in self.successors])
        return f"BasicBlock(\n    label={repr(self.label)},\n    predecessors={predecessors_str},\n    successors={successors_str},\n    children={pnodes_str}\n)"

    def iter_commands(self):
        yield from (cn.cmd for cn in self.program_nodes if not cn.is_pseudo)

    def add_stmt(self, stmt: Statement, /):
        self.program_nodes.append(ProgramNode(stmt))


class ProgramNode(ControlFlowNode["ProgramNode"]):
    def __init__(
        self,
        stmt: Statement,
        *,
        in_edges: list[ControlFlowEdge["ProgramNode"]] | None = None,
        out_edges: list[ControlFlowEdge["ProgramNode"]] | None = None,
    ):
        super().__init__(in_edges=in_edges, out_edges=out_edges)
        self.stmt = stmt

    @property
    def is_pseudo(self):
        return isinstance(self.stmt, PseudoStmt)

    @property
    def cmd(self):
        assert (
            not self.is_pseudo
        ), "Attempting to access the command of a pseudo program node"
        assert not isinstance(self.stmt, PseudoStmt)
        return self.stmt.cmd

    def __eq__(self, other):
        return id(self) == id(other)

    def __hash__(self):
        return hash(id(self))

    def __str__(self):
        if self.is_pseudo:
            return f"pseudo {typing.cast(PseudoStmt, self.stmt).label}"
        else:
            return str(self.cmd)

    def __repr__(self):
        cmd_str = repr(self.cmd) if not self.is_pseudo else ""
        return f"{self.__class__.__name__}({cmd_str})"
