"""Run the analysis pipeline for a CMake file or project and report diagnostics."""

from cmakesonar.models import *
from . import (
    constraint_generator,
    type_analyzer,
    utils,
    cmake_parser,
    abstract_syntax_tree_builder,
    control_flow_graph_builder,
)
import sys, os

def main():
    if len(sys.argv) < 3:
        print("Usage: python cmakesonar.py -f/-d <path_to_cmake_file>")
        sys.exit(1)

    path = os.path.normpath(sys.argv[2])
    dir: str | None = None
    if sys.argv[1] == "-d":
        dir = path
        path = os.path.join(path, "CMakeLists.txt")
        if not os.path.exists(path):
            print(f"File {path} does not exist.")
            sys.exit(1)
        sys.stdout = open(os.path.join(dir,"output.ansi"), "w")
    elif sys.argv[1] == "-f":
        if not os.path.exists(path):
            print(f"File {path} does not exist.")
            sys.exit(1)
    else:
        print("Usage: python cmakesonar.py -f/-d <path_to_cmake_file>")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    src = utils.normalize_cmake_code(src)

    issues: dict[str, list[Issue]] = {}

    comp_unit, tokens = cmake_parser.parse_cmake(src, issues=issues, path=dir)

    root_block = abstract_syntax_tree_builder.build_abstract_syntax_tree(
        comp_unit, issues=issues
    )

    control_flow_graph = control_flow_graph_builder.build_control_flow_graph(
        root_block, issues=issues, root_dir=dir if dir else "default"
    )

    constraints = constraint_generator.generate_constraints(
        control_flow_graph, issues=issues
    )

    _ = type_analyzer.analyze_types(control_flow_graph, constraints, issues=issues)

    utils.print_issues(
        issues,
        path=path,
        src=src,
        tokens=tokens,
    )
