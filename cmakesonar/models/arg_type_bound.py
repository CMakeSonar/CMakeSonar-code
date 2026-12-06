"""Define type bounds and dereference rules for CMake command arguments."""

from .ast import *
from .semantics import *
from enum import Enum

class ArgumentTypeBound:
    @classmethod
    def initialize_type_bound(cls):
        cls.type_bound = {
            "file": {
                "GLOB": List(cls.return_union_path()),
                "GLOB_RECURSE": cls.return_union_path(),
                "COPY":List(cls.return_union_path()),
                "FILES": List(cls.return_union_path()),
                "RELATIVE": cls.return_union_path(),
                "DIRECTORY": cls.return_union_path(),
                "DIRECTORIES": List(cls.return_union_path()),
                "FILE": List(cls.return_union_path()),
                "DESTINATION": cls.return_union_path(),
                "RENAME": cls.return_union_path(),
                "WRITE": cls.return_union_path(),
                "APPEND": cls.return_union_path(),
                "REMOVE": cls.return_union_path(),
                "REMOVE_RECURSE": cls.return_union_path(),
            },
            "add_subdirectory": {
                "default" : List(cls.return_union_path()),
            },
            "add_library": {
                "default": List(cls.return_union_path()),
            },
            "include":{
                "default": List(cls.return_union_path()),
            },
            "include_directories": {
                "default": List(cls.return_union_path()),
            },
            "add_executable": {
                "default": List(cls.return_union_path()),
            },
            "install": {
                "DIRECTORY": List(cls.return_union_path()),
                "DESTINATION": cls.getRelPath(),
                "FILES": cls.getFileList(),  
            },
            "aux_source_directory": {
                "default": cls.return_union_path(),
            },
            "target_include_directories": {
                "INTERFACE": List(cls.return_union_path()),
                "PUBLIC": List(cls.return_union_path()),
                "PRIVATE": List(cls.return_union_path()),
            },
            "target_sources": {
                "INTERFACE": List(cls.return_union_path()),
                "PUBLIC": List(cls.return_union_path()),
                "PRIVATE": List(cls.return_union_path()),
            },
            "target_link_libraries": {
                "INTERFACE": List(cls.return_union_path()),
                "PUBLIC": List(cls.return_union_path()),
                "PRIVATE": List(cls.return_union_path()),
            },

            "if":{
                "EXISTS": cls.return_union_path(),
                "IS_DIRECTORY": cls.return_union_path(),
            },
            "add_custom_command": {
                "OUTPUT": List(cls.return_union_path()),
            },
            "find_file":{
                "PATHS": List(cls.return_union_path()),
            },
            "set_target_properties":{
                "RUNTIME_OUTPUT_DIRECTORY": List(cls.return_union_path()),
                "LIBRARY_OUTPUT_DIRECTORY": List(cls.return_union_path()),
                "ARCHIVE_OUTPUT_DIRECTORY": List(cls.return_union_path()),
                "INCLUDE_DIRECTORIES": List(cls.return_union_path()),
                "LINK_DIRECTORIES": List(cls.return_union_path()),
            },
            "configure_file": {
                "default": List(cls.return_union_path()),
            },
            "string": {
                "REPLACE": List(cls.return_union_path()),
            },
        }

    @classmethod
    def initialize_need_deref(cls):
        cls.need_deref = {
            "foreach":{
                "default": DeRefType.NEED_OR_CONST,
                "ITEMS": DeRefType.NEED_OR_CONST,
                "LISTS": DeRefType.VAR,
                "ZIP_LISTS": DeRefType.VAR,  
            },
        }

    @classmethod
    def has_type_bound(cls, command : str, subCommand : str = "") -> bool:
        return command in ArgumentTypeBound.type_bound and subCommand != "" and subCommand in ArgumentTypeBound.type_bound[command]

    @classmethod
    def has_need_deref(cls, command : str, subCommand : str = "") -> bool:
        return command in ArgumentTypeBound.need_deref and subCommand != "" and subCommand in ArgumentTypeBound.need_deref[command]

    @staticmethod
    def getBound(command : str, subCommand : str):
        try:
            return ArgumentTypeBound.type_bound[command][subCommand]
        except KeyError:
            raise Exception(f"Type bound for {command} with subcommand {subCommand} not found.")

    @staticmethod
    def return_union_path() ->Type:
        return Path(leading_slash_flag=FlagParam.UNION, trailing_slash_flag=FlagParam.UNION)

    @staticmethod
    def getRelPath() -> Type:
        return Path.relative(trailing_slash_flag=FlagParam.UNION)

    @staticmethod
    def getFileList() -> Type:
        return List(Path(leading_slash_flag=FlagParam.UNION, trailing_slash_flag=FlagParam.FALSE))
