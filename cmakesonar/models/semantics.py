"""Define CMake types, type operations, and analysis constraints."""

from .ast import *
from cmakesonar.common import typing
from abc import ABC as AbstractBaseClass, abstractmethod
from enum import Enum, auto
from functools import cache
import re
from .parsing import *

class DeRefType(Enum):
    NEED_OR_CONST = 1
    VAR = 2


class Type(AbstractBaseClass):
    def __eq__(self, other):
        return type(self) == type(other)

    def __hash__(self):
        return hash((type(self),))

    def __str__(self):
        return self.to_string(exact=False)

    def __repr__(self):
        return self.to_string(exact=True)

    @abstractmethod
    def to_string(self, *, exact: bool) -> str: ...

    def try_convert(self, bound: "Type") -> "Type | None":
        if self.is_compatible_with(bound, allow_conversion=False):
            return self
        for t in self.conversion_candidates():
            if t.is_compatible_with(bound, allow_conversion=False):
                return t.try_constrain(bound)

    def is_compatible_with(
        self, other: "Type", *, allow_conversion: bool = True
    ) -> bool:
        if (
            result := self._is_compatible_with(other, allow_conversion=allow_conversion)
        ) is not NotImplemented:
            return result
        return self.is_subtype_of(other) or (
            allow_conversion
            and any(
                t.is_compatible_with(other, allow_conversion=False)
                for t in self.conversion_candidates()
            )
        )

    def _is_compatible_with(
        self, other: "Type", *, allow_conversion: bool = True
    ) -> bool:
        return NotImplemented

    def is_subtype_of(self, other: "Type") -> bool:
        if isinstance(self, Any) or isinstance(other, Any):
            return True
        if (result := self._is_subtype_of(other)) is not NotImplemented:
            return result
        if (result := other._is_supertype_of(self)) is not NotImplemented:
            return result
        return self == other

    def _is_subtype_of(self, other: "Type") -> bool:
        return NotImplemented

    def _is_supertype_of(self, other: "Type") -> bool:
        return NotImplemented

    def conversion_candidates(self) -> list["Type"]:
        types = self._conversion_candidates()
        tuples = {(t, 1) for t in types}
        while True:
            _tuples = tuples.copy()
            for t, dist in _tuples:
                for t_conv in t._conversion_candidates():
                    if t_conv not in types:
                        types.add(t_conv)
                        tuples.add((t_conv, dist + 1))
            if tuples == _tuples:
                return [t for t, _ in sorted(tuples, key=lambda tup: tup[1])]

    def _conversion_candidates(self) -> set["Type"]:
        return set()

    def try_constrain(self, bound: "Type") -> "Type":
        return self

    def narrow(self, bound: "Type") -> "Type":
        return narrow(self, bound)

    def substituted(
        self,
        match_fn: typing.Callable[["Type"], bool],
        replace_fn: typing.Callable[..., "Type"],
    ) -> "Type":
        if match_fn(self):
            return replace_fn(self)
        return self

    @classmethod
    def join(cls, *types: "Type") -> "Type":
        join_types: set[Type] = set()
        union_types: set[Type] = set()
        strings: set[PathLike] = set()
        paths: set[Path] = set()
        lists: set[List] = set()
        refs: set[Ref] = set()
        for t in types:
            if isinstance(t, ErrorType):
                return ErrorType()
            elif isinstance(t, Union):
                union_types.update(t.types)
            else:
                union_types.add(t)
        if any(isinstance(t, Top) for t in union_types):
            return Top()
        if any(isinstance(t, Any) for t in union_types):
            return Any()
        for t in union_types:
            if isinstance(t, Bottom):
                continue
            elif isinstance(t, Top):
                return Top()
            elif isinstance(t, PathLike):
                strings.add(t)
            elif isinstance(t, Path):
                paths.add(t)
            elif isinstance(t, List):
                lists.add(t)
            elif isinstance(t, Ref):
                refs.add(t)
            else:
                join_types.add(t)

        def join_flags(flags: typing.Iterable[FlagParam]):
            flags = set(flags)
            if FlagParam.ANY in flags:
                return FlagParam.ANY
            elif FlagParam.UNKNOWN in flags:
                return FlagParam.UNKNOWN
            elif FlagParam.UNION in flags:
                return FlagParam.UNION
            elif len(flags) == 1:
                return next(iter(flags))
            else:
                return FlagParam.UNION

        if strings and all(isinstance(t, Text) for t in strings):
            join_types.add(Text())
        elif strings:
            join_types.add(
                PathLike.from_flags(
                    join_flags(t.flags[i] for t in strings)
                    for i in range(len(PathLike().flags))
                )
            )
        if paths:
            join_types.add(
                Path.from_flags(
                    join_flags(t.flags[i] for t in paths)
                    for i in range(len(Path().flags))
                )
            )
        if lists:
            join_types.add(List(Type.join(*(l.element_type for l in lists))))
        if refs:
            join_types.add(Ref(Type.join(*(r.referent_type for r in refs))))

        _join_types: set[Type] = join_types.copy()
        for t1 in _join_types:
            for t2 in _join_types:
                if (
                    t1 != t2
                    and t1 in join_types
                    and t2 in join_types
                    and t1.is_subtype_of(t2)
                ):
                    join_types.remove(t1)

        if not join_types:
            return Bottom()
        if len(join_types) == 1:
            return next(iter(join_types))

        return Union(tuple(join_types))

    @classmethod
    def meet(cls, *types: "Type") -> "Type":
        meet_types: set[Type] = set()
        intersection_types: set[Type] = set()
        strings: set[PathLike] = set()
        paths: set[Path] = set()
        lists: set[List] = set()
        refs: set[Ref] = set()
        for t in types:
            if isinstance(t, ErrorType):
                return ErrorType()
            elif isinstance(t, Union):
                return Type.join(
                    *(Type.meet(u, *(ty for ty in types if ty != t)) for u in t.types)
                )
            else:
                intersection_types.add(t)
        if any(isinstance(t, Any) for t in intersection_types):
            rest = [t for t in intersection_types if not isinstance(t, Any)]
            if not rest:
                return Any()
            if any(isinstance(t, Bottom) for t in rest):
                return Bottom()
            if all(isinstance(t, Top) for t in rest):
                return Any()
            return Type.meet(*rest)
        for t in intersection_types:
            if isinstance(t, Top):
                continue
            elif isinstance(t, Bottom):
                return Bottom()
            elif isinstance(t, PathLike):
                strings.add(t)
            elif isinstance(t, Path):
                paths.add(t)
            elif isinstance(t, List):
                lists.add(t)
            elif isinstance(t, Ref):
                refs.add(t)
            else:
                meet_types.add(t)

        def meet_flags(flags: typing.Iterable[FlagParam]) -> FlagParam | None:
            flags = set(flags)
            if FlagParam.UNKNOWN in flags:
                return FlagParam.UNKNOWN
            elif len(flags) == 1:
                return next(iter(flags))
            elif len(set(f for f in flags if f != FlagParam.ANY)) == 1:
                return next(f for f in flags if f != FlagParam.ANY)
            elif (
                len(set(f for f in flags if f not in (FlagParam.UNION, FlagParam.ANY)))
                == 1
            ):
                return next(
                    f for f in flags if f not in (FlagParam.UNION, FlagParam.ANY)
                )
            else:
                return None

        conflict = False
        if strings:
            merged_flags = [
                meet_flags(t.flags[i] for t in strings)
                for i in range(len(PathLike().flags))
            ]
            if None in merged_flags:
                conflict = True
            else:
                meet_types.add(PathLike.from_flags(typing.cast(list[FlagParam], merged_flags)))
        if paths:
            merged_flags = [
                meet_flags(t.flags[i] for t in paths)
                for i in range(len(Path().flags))
            ]
            if None in merged_flags:
                conflict = True
            else:
                meet_types.add(Path.from_flags(typing.cast(list[FlagParam], merged_flags)))
        if lists:
            meet_element_type = Type.meet(*(l.element_type for l in lists))
            if not isinstance(meet_element_type, Bottom):
                meet_types.add(List(meet_element_type))
        if refs:
            meet_referent_type = Type.meet(*(r.referent_type for r in refs))
            if not isinstance(meet_referent_type, Bottom):
                meet_types.add(Ref(meet_referent_type))

        _meet_types = meet_types.copy()
        for t1 in _meet_types:
            for t2 in _meet_types:
                if (
                    t1 != t2
                    and t1 in meet_types
                    and t2 in meet_types
                    and t1.is_subtype_of(t2)
                ):
                    meet_types.remove(t2)

        if not meet_types:
            return Bottom() if conflict else Top()
        if len(meet_types) == 1:
            return next(iter(meet_types))

        return Bottom()


class Num(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Num"

    def _is_subtype_of(self, other: Type) -> bool:
        return isinstance(other, NumLike) or NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        return {NumLike()}


class Bool(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Bool"

    def _is_subtype_of(self, other: Type) -> bool:
        return (
            isinstance(other, BoolLike)
            or (
                isinstance(other, PathLike)
                and all(f in (FlagParam.ANY, FlagParam.UNKNOWN) for f in other.flags)
            )
            or NotImplemented
        )

    def _conversion_candidates(self) -> set[Type]:
        return {BoolLike()}

    def _is_supertype_of(self, other: Type) -> bool:
        return not isinstance(other, List)


class FlagParam(Enum):
    FALSE = auto()
    TRUE = auto()
    UNION = auto()
    UNKNOWN = auto()
    ANY = auto()

    def __le__(self, other: "FlagParam"):
        return (
            self == other
            or (self in (FlagParam.TRUE, FlagParam.FALSE) and other == FlagParam.UNION)
            or self == FlagParam.ANY
        )

    def __str__(self) -> str:
        if self == FlagParam.FALSE:
            return "0"
        elif self == FlagParam.TRUE:
            return "1"
        elif self == FlagParam.UNION:
            return "X"
        elif self == FlagParam.UNKNOWN:
            return "?"
        elif self == FlagParam.ANY:
            return "*"
        else:
            assert False

    def try_constrain(self, bound: "FlagParam") -> "FlagParam":
        if self == FlagParam.UNKNOWN:
            return bound
        else:
            return self

    def substituted(
        self,
        match_fn: typing.Callable[[Type], bool],
        replace_fn: typing.Callable[..., Type],
    ) -> "FlagParam":
        if self == FlagParam.UNKNOWN:
            t = Any()
        elif self == FlagParam.ANY:
            t = Top()
        else:
            t = None

        if t is not None and match_fn(t):
            t_replaced = replace_fn(t)
            if isinstance(t_replaced, Any):
                return FlagParam.UNKNOWN
            elif isinstance(t_replaced, Top):
                return FlagParam.ANY
            else:
                assert False
        else:
            return self

    @classmethod
    def negate(cls, flag: "FlagParam") -> "FlagParam":
        if flag == cls.TRUE:
            return cls.FALSE
        elif flag == cls.FALSE:
            return cls.TRUE
        elif flag == cls.UNION:
            return cls.UNION
        elif flag == cls.UNKNOWN:
            return cls.UNKNOWN
        elif flag == cls.ANY:
            return cls.ANY
        else:
            assert False


class PathTrait(Enum):
    Absolute = auto()
    File = auto()
    Sep = auto()
    NSep = auto()
    PTAny = auto()

    def __le__(self, other: "PathTrait"):
        return (
            self is other
            or (self is PathTrait.Absolute and other is PathTrait.Sep)
            or (self is PathTrait.File and other is PathTrait.NSep)
            or other is PathTrait.PTAny
        )


def compatible(pt_r: PathTrait, pt_l: PathTrait) -> bool:
    return (
        (pt_r, pt_l) in ((PathTrait.Sep, PathTrait.NSep), (PathTrait.NSep, PathTrait.Sep))
        or pt_r is PathTrait.PTAny
        or pt_l is PathTrait.PTAny
    )


def traits_of(flag: FlagParam) -> frozenset[PathTrait]:
    if flag == FlagParam.TRUE:
        return frozenset((PathTrait.Sep,))
    elif flag == FlagParam.FALSE:
        return frozenset((PathTrait.NSep,))
    elif flag == FlagParam.UNION:
        return frozenset((PathTrait.Sep, PathTrait.NSep))
    else:
        return frozenset((PathTrait.PTAny,))


@cache
def _boundary_is_subtype(flag: FlagParam, bound_flag: FlagParam) -> bool:
    return all(
        any(trait <= bound for bound in traits_of(bound_flag))
        for trait in traits_of(flag)
    )


def concat_conflicts(trailing_flag: FlagParam, leading_flag: FlagParam) -> tuple[bool, bool]:
    conflicts = {
        (r, l)
        for r in traits_of(trailing_flag)
        for l in traits_of(leading_flag)
        if not compatible(r, l)
    }
    return (
        any(r is PathTrait.NSep for r, _ in conflicts),
        any(r is PathTrait.Sep for r, _ in conflicts),
    )


def _trait_str(flag: FlagParam, *, file_trait: bool = False) -> str:
    if flag == FlagParam.TRUE:
        return "Sep"
    elif flag == FlagParam.FALSE:
        return "File" if file_trait else "NSep"
    elif flag == FlagParam.UNION:
        return "Sep|File" if file_trait else "Sep|NSep"
    elif flag == FlagParam.UNKNOWN:
        return "?"
    else:
        return "PTAny"


class Top(Type):
    def to_string(self, *, exact: bool) -> str:
        if exact:
            return "Top"
        else:
            return "⊤"

    def _is_supertype_of(self, other: Type) -> bool:
        return True


class Bottom(Type):
    def to_string(self, *, exact: bool) -> str:
        if exact:
            return "Bottom"
        else:
            return "⊥"

    def _is_subtype_of(self, other: Type) -> bool:
        return True


class DefinedType(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Defined"

    def _is_supertype_of(self, other: Type) -> bool:
        return not Undef().is_subtype_of(other)


class ErrorType(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Error"

    def _is_subtype_of(self, other: Type) -> bool:
        return False

    def _is_supertype_of(self, other: Type) -> bool:
        return False


class NullArgType(Type):
    def to_string(self, *, exact: bool) -> str:
        return "NullArg"


class Undef(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Undef"

    def _is_subtype_of(self, other: Type) -> bool:
        return isinstance(other, Empty) or NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        return {Empty()}


class Any(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Any"

    def _is_compatible_with(
        self, other: Type, *, allow_conversion: bool = True
    ) -> bool:
        return True

    def try_constrain(self, bound: Type) -> Type:
        return bound


class Union(Type):
    def __init__(self, types: tuple[Type, ...]):
        self.types = types

    def __eq__(self, other):
        return isinstance(other, Union) and set(self.types) == set(other.types)

    def __hash__(self):
        return hash((type(self), frozenset(self.types)))

    def to_string(self, *, exact: bool) -> str:
        types = set(self.types)

        return " ∨ ".join(
            st.to_string(exact=exact)
            for st in sorted(types, key=lambda t: (str(t), hash(t)))
        )

    def _is_compatible_with(
        self, other: Type, *, allow_conversion: bool = True
    ) -> bool:
        return (
            all(
                t.is_compatible_with(other, allow_conversion=allow_conversion)
                for t in self.types
            )
            or NotImplemented
        )

    def _is_subtype_of(self, other: Type) -> bool:
        return all(t.is_subtype_of(other) for t in self.types) or NotImplemented

    def _is_supertype_of(self, other: Type) -> bool:
        return any(other.is_subtype_of(t) for t in self.types) or NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        result: set[Type] = set()
        for t in self.types:
            for t_conv in t._conversion_candidates():
                result.add(Type.join(t_conv, *(u for u in self.types if u != t)))
        return result

    def try_constrain(self, bound: Type) -> Type:
        return Type.join(*(t.try_constrain(bound) for t in self.types))

    def substituted(
        self,
        match_fn: typing.Callable[[Type], bool],
        replace_fn: typing.Callable[..., Type],
    ):
        if match_fn(self):
            return replace_fn(self)
        else:
            return Union(
                tuple(t.substituted(match_fn, replace_fn) for t in self.types)
            )

    def hasList(self):
        return any(isinstance(t, List) for t in self.types)


class PathLike(Type):
    def __init__(
        self,
        *,
        leading_slash_flag: FlagParam | None = None,
        trailing_slash_flag: FlagParam | None = None,
        flags: typing.Iterable[FlagParam] | None = None,
        lcl : bool = False ,
        rcl : bool = False,
    ):
        self.flags = flags or (
            leading_slash_flag or FlagParam.ANY,
            trailing_slash_flag or FlagParam.ANY,
        )
        self.lcl = lcl
        self.rcl = rcl  

    def __eq__(self, other):
        return type(self) is type(other) and self.flags == other.flags

    def __hash__(self):
        return hash((type(self), self.flags))

    @classmethod
    def from_flags(cls, /, flags: typing.Iterable[FlagParam]):
        return cls(flags=flags)

    @property
    def flags(self) -> tuple[FlagParam, ...]:
        return self.leading_slash_flag, self.trailing_slash_flag

    @flags.setter
    def flags(self, flags: typing.Iterable[FlagParam]):
        self.leading_slash_flag, self.trailing_slash_flag = flags

    def to_string(self, *, exact: bool) -> str:
        if not exact:
            return "PathLike"
        return f"PathLike({_trait_str(self.leading_slash_flag)}, {_trait_str(self.trailing_slash_flag)})"

    def _is_compatible_with(
        self, other: Type, *, allow_conversion: bool = True
    ) -> bool:
        return (
            isinstance(other, PathLike)
            and all(
                f1 == FlagParam.UNKNOWN or f2 == FlagParam.UNKNOWN or f1 <= f2
                for f1, f2 in zip(self.flags, other.flags)
            )
            or NotImplemented
        )

    def _is_subtype_of(self, other: Type) -> bool:
        return (
            isinstance(other, PathLike)
            and all(f1 <= f2 for f1, f2 in zip(self.flags, other.flags))
        ) or NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        return {
            List(self),
            Ref(Any()),
            Path(
                leading_slash_flag=self.leading_slash_flag,
                trailing_slash_flag=self.trailing_slash_flag,
            ),
        }

    def try_constrain(self, bound: Type) -> Type:
        bound = Type.meet(self, bound)
        if isinstance(bound, PathLike):
            return PathLike.from_flags(
                f.try_constrain(fb) for f, fb in zip(self.flags, bound.flags)
            )
        else:
            return self

    def substituted(
        self,
        match_fn: typing.Callable[[Type], bool],
        replace_fn: typing.Callable[..., Type],
    ):
        if match_fn(self):
            return replace_fn(self)
        else:
            return PathLike.from_flags(
                f.substituted(match_fn, replace_fn) for f in self.flags
            )


class Path(Type):
    def __init__(
        self,
        *,
        absolute_flag: FlagParam | None = None,
        relative_flag: FlagParam | None = None,
        leading_slash_flag: FlagParam | None = None,
        trailing_slash_flag: FlagParam | None = None,
        flags: typing.Iterable[FlagParam] | None = None,
    ):
        self.flags = flags or (
            absolute_flag or FlagParam.ANY,
            relative_flag or FlagParam.ANY,
            leading_slash_flag or FlagParam.ANY,
            trailing_slash_flag or FlagParam.ANY,
        )
        self.error_span : Span | None = None
        self.error_message : str | None = None

    def __eq__(self, other):
        return isinstance(other, Path) and self.flags == other.flags

    def __hash__(self):
        return hash((type(self), self.flags))

    @classmethod
    def absolute(cls, *, trailing_slash_flag=FlagParam.ANY):
        return cls(
            absolute_flag=FlagParam.TRUE,
            relative_flag=FlagParam.FALSE,
            leading_slash_flag=FlagParam.TRUE,
            trailing_slash_flag=trailing_slash_flag,
        )

    @classmethod
    def relative(cls, *, trailing_slash_flag=FlagParam.ANY):
        return cls(
            absolute_flag=FlagParam.FALSE,
            relative_flag=FlagParam.TRUE,
            leading_slash_flag=FlagParam.FALSE,
            trailing_slash_flag=trailing_slash_flag,
        )

    @classmethod
    def from_flags(cls, /, flags: typing.Iterable[FlagParam]):
        return cls(flags=flags)

    @property
    def flags(self) -> tuple[FlagParam, ...]:
        return (
            self.absolute_flag,
            self.relative_flag,
            self.leading_slash_flag,
            self.trailing_slash_flag,
        )

    @flags.setter
    def flags(self, flags: typing.Iterable[FlagParam]):
        (
            self.absolute_flag,
            self.relative_flag,
            self.leading_slash_flag,
            self.trailing_slash_flag,
        ) = flags

        if self.absolute_flag == FlagParam.TRUE:
            assert self.relative_flag == FlagParam.FALSE
        if self.relative_flag == FlagParam.TRUE:
            assert self.absolute_flag == FlagParam.FALSE
        if self.absolute_flag == FlagParam.FALSE:
            assert self.relative_flag != FlagParam.FALSE

    def to_string(self, *, exact: bool) -> str:
        if not exact:
            return "Path"
        left = (
            "Absolute"
            if self.absolute_flag == FlagParam.TRUE
            else _trait_str(self.leading_slash_flag)
        )
        return f"Path({left}, {_trait_str(self.trailing_slash_flag, file_trait=True)})"

    def _is_compatible_with(
        self, other: Type, *, allow_conversion: bool = True
    ) -> bool:
        return (
            isinstance(other, Path)
            and all(
                f1 == FlagParam.UNKNOWN or f2 == FlagParam.UNKNOWN or f1 <= f2
                for f1, f2 in zip(
                    self.flags[2:], other.flags[2:]
                )
            )
            or NotImplemented
        )

    def _is_subtype_of(self, other: Type) -> bool:
        if isinstance(other, Path):
            return all(f1 <= f2 for f1, f2 in zip(self.flags, other.flags))
        if type(other) is PathLike:
            return all(
                _boundary_is_subtype(flag, bound_flag)
                for flag, bound_flag in zip(self._pathlike_flags, other.flags)
            )
        return NotImplemented

    @property
    def _pathlike_flags(self) -> tuple[FlagParam, FlagParam]:
        leading = (
            FlagParam.TRUE if self.absolute_flag == FlagParam.TRUE else self.leading_slash_flag
        )
        return leading, self.trailing_slash_flag

    def _conversion_candidates(self) -> set[Type]:
        return {
            List(self),
            PathLike.from_flags(self._pathlike_flags),
        }

    def try_constrain(self, bound: Type) -> Type:
        bound = Type.meet(self, bound)
        if isinstance(bound, Path):
            return Path.from_flags(
                f.try_constrain(fb) for f, fb in zip(self.flags, bound.flags)
            )
        else:
            return self

    def substituted(
        self,
        match_fn: typing.Callable[[Type], bool],
        replace_fn: typing.Callable[..., Type],
    ):
        if match_fn(self):
            return replace_fn(self)
        else:
            return Path.from_flags(
                f.substituted(match_fn, replace_fn) for f in self.flags
            )


class Empty(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Empty"

    def _conversion_candidates(self) -> set[Type]:
        return {List(Bottom()), PathLike()}


class TargetType(Type):
    def to_string(self, *, exact: bool) -> str:
        return "Target"


class NumLike(Type):
    def to_string(self, *, exact: bool) -> str:
        return "NumLike"

    def _is_subtype_of(self, other: Type) -> bool:
        return (
            isinstance(other, PathLike)
            and all(f in (FlagParam.ANY, FlagParam.UNKNOWN) for f in other.flags)
        ) or NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        return {List(NumLike()), PathLike()}


class List(Type):
    def __init__(self, element_type: Type | None = None):
        self.element_type = element_type or Top()

    def __eq__(self, other):
        return isinstance(other, List) and self.element_type == other.element_type

    def __hash__(self):
        return hash((type(self), self.element_type))

    def to_string(self, *, exact: bool) -> str:
        element_type_str = (
            ""
            if not exact and isinstance(self.element_type, Top)
            else f"({self.element_type.to_string(exact=exact)})"
        )
        return f"List{element_type_str}"

    def _is_compatible_with(
        self, other: Type, *, allow_conversion: bool = True
    ) -> bool:
        return (
            isinstance(other, List)
            and self.element_type.is_compatible_with(
                other.element_type, allow_conversion=allow_conversion
            )
            or NotImplemented
        )

    def _is_subtype_of(self, other: Type) -> bool:
        return (
            isinstance(other, List)
            and self.element_type.is_subtype_of(other.element_type)
            or NotImplemented
        )

    def _conversion_candidates(self) -> set[Type]:
        return {
            List(c)
            for c in self.element_type._conversion_candidates()
            if not isinstance(c, List)
        }

    def try_constrain(self, bound: Type) -> Type:
        bound = Type.meet(self, bound)
        if isinstance(bound, List):
            return List(self.element_type.try_constrain(bound.element_type))
        else:
            return self

    def substituted(
        self,
        match_fn: typing.Callable[[Type], bool],
        replace_fn: typing.Callable[..., Type],
    ):
        if match_fn(self):
            return replace_fn(self)
        else:
            return List(self.element_type.substituted(match_fn, replace_fn))


class Ref(Type):
    def __init__(self, referent_type: Type | None = None):
        self.referent_type = referent_type or Top()

    def __eq__(self, other):
        return isinstance(other, Ref) and self.referent_type == other.referent_type

    def __hash__(self):
        return hash((type(self), self.referent_type))

    def to_string(self, *, exact: bool) -> str:
        referent_type_str = (
            ""
            if not exact and isinstance(self.referent_type, Top)
            else f"({self.referent_type.to_string(exact=exact)})"
        )
        return f"Ref{referent_type_str}"

    def _is_compatible_with(
        self, other: Type, *, allow_conversion: bool = True
    ) -> bool:
        return (
            isinstance(other, Ref)
            and self.referent_type.is_compatible_with(
                other.referent_type, allow_conversion=allow_conversion
            )
            or NotImplemented
        )

    def _is_subtype_of(self, other: Type) -> bool:
        if isinstance(other, Ref):
            return self.referent_type.is_subtype_of(other.referent_type)
        if type(other) is PathLike:
            return all(
                flag in (FlagParam.ANY, FlagParam.UNKNOWN)
                for flag in other.flags
            )
        return NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        return typing.cast(
            set[Type],
            {List(self)}.union(
                {Ref(c) for c in self.referent_type._conversion_candidates()}
            ),
        )

    def try_constrain(self, bound: Type) -> Type:
        bound = Type.meet(self, bound)
        if isinstance(bound, Ref):
            return List(self.referent_type.try_constrain(bound.referent_type))
        else:
            return self

    def substituted(
        self,
        match_fn: typing.Callable[[Type], bool],
        replace_fn: typing.Callable[..., Type],
    ):
        if match_fn(self):
            return replace_fn(self)
        else:
            return Ref(self.referent_type.substituted(match_fn, replace_fn))


class BoolLike(Type):
    def to_string(self, *, exact: bool) -> str:
        return "BoolLike"

    def _is_subtype_of(self, other: Type) -> bool:
        return (
            isinstance(other, PathLike)
            and all(f in (FlagParam.ANY, FlagParam.UNKNOWN) for f in other.flags)
        ) or NotImplemented

    def _conversion_candidates(self) -> set[Type]:
        return {PathLike()}


class Text(PathLike):
    def to_string(self, *, exact: bool) -> str:
        return "Text"

    def substituted(self, match_fn, replace_fn) -> "Text":
        return self


class Intersection(Type):
    def __init__(self, left: "Type", right: "Type"):
        self.left = left
        self.right = right

    def to_string(self, *, exact: bool) -> str:
        return f"{self.left.to_string(exact=exact)} ∧ {self.right.to_string(exact=exact)}"


def elem(type_: Type) -> Type:
    if isinstance(type_, List):
        return type_.element_type
    elif isinstance(type_, Union):
        return Type.join(*(elem(t) for t in type_.types))
    else:
        return type_


def narrow(type_: Type, bound: Type) -> Type:
    if isinstance(type_, Union):
        return Type.join(*(narrow(t, bound) for t in type_.types))
    elif isinstance(bound, Num) and isinstance(type_, NumLike):
        return Num()
    elif isinstance(bound, Bool) and isinstance(type_, BoolLike):
        return Bool()
    elif isinstance(bound, Path) and isinstance(type_, PathLike):
        leading = _meet_flag(type_.leading_slash_flag, bound.leading_slash_flag)
        trailing = _meet_flag(type_.trailing_slash_flag, bound.trailing_slash_flag)
        if leading is None or trailing is None:
            return type_
        return Path(
            absolute_flag=bound.absolute_flag,
            relative_flag=bound.relative_flag,
            leading_slash_flag=leading,
            trailing_slash_flag=trailing,
        )
    else:
        return type_.try_constrain(bound)


def _meet_flag(f1: FlagParam, f2: FlagParam) -> FlagParam | None:
    if f1 == f2:
        return f1
    elif f1 in (FlagParam.ANY, FlagParam.UNKNOWN):
        return f2
    elif f2 in (FlagParam.ANY, FlagParam.UNKNOWN):
        return f1
    elif f1 == FlagParam.UNION:
        return f2
    elif f2 == FlagParam.UNION:
        return f1
    return None


def special_string_handling(var_name: str, type_: Type) -> Type:
    if not isinstance(type_, PathLike):
        return type_
    if re.search(r"SUFFIX", var_name, re.IGNORECASE):
        return PathLike(
            leading_slash_flag=FlagParam.ANY,
            trailing_slash_flag=type_.trailing_slash_flag,
        )
    elif re.search(r"PREFIX", var_name, re.IGNORECASE):
        return PathLike(
            leading_slash_flag=type_.leading_slash_flag,
            trailing_slash_flag=FlagParam.ANY,
        )
    return type_


class Variable:
    def __init__(self, name: str):
        self.name = name

    def __eq__(self, other):
        return isinstance(other, Variable) and self.name == other.name

    def __hash__(self):
        return hash(self.name)

    def __str__(self):
        return f"{self.name}"

    def __repr__(self):
        return f"{self.__class__.__name__}({self.name})"


class VarRef:
    def __init__(self, name_expr: "Expression"):
        self.name_expr = name_expr

    def __eq__(self, other):
        return isinstance(other, VarRef) and self.name_expr == other.name_expr

    def __hash__(self):
        return hash(self.name_expr)

    def __str__(self):
        return f"{self.name_expr}"

    def __repr__(self):
        return f"{self.__class__.__name__}({repr(self.name_expr)})"


class Constraint(AbstractBaseClass):
    @abstractmethod
    def __eq__(self, other) -> bool: ...

    @abstractmethod
    def __hash__(self) -> int: ...

    @abstractmethod
    def __repr__(self) -> str: ...


class VarTypeBound(Constraint):
    def __init__(
        self,
        var_ref: VarRef,
        bound: Type,
        err_msg_fn: typing.Callable[[Type, Type], str] | None = None,
    ):
        self.var_ref = var_ref
        self.bound = bound
        self.err_msg_fn = err_msg_fn

    def __eq__(self, other):
        return (
            isinstance(other, VarTypeBound)
            and self.var_ref == other.var_ref
            and self.bound == other.bound
        )

    def __hash__(self):
        return hash((type(self), self.var_ref, self.bound))

    def __repr__(self):
        return f"typeof {self.var_ref} <: {self.bound.to_string(exact=True)}"


class VarTypeAssign(Constraint):
    def __init__(self, var_ref: VarRef, type_: Type):
        self.var_ref = var_ref
        self.type = type_

    def __eq__(self, other):
        return (
            isinstance(other, VarTypeAssign)
            and self.var_ref == other.var_ref
            and self.type == other.type
        )

    def __hash__(self):
        return hash((type(self), self.var_ref, self.type))

    def __repr__(self):
        return f"typeof {self.var_ref} <- {self.type.to_string(exact=True)}"


class ExprTypeBound(Constraint):
    def __init__(
        self, expr: Expression, bound: Type, *, allow_invalid_concat: bool = False
    ):
        self.expr = expr
        self.bound = bound
        self.allow_invalid_concat = allow_invalid_concat

    def __eq__(self, other):
        return (
            isinstance(other, ExprTypeBound)
            and self.expr == other.expr
            and self.bound == other.bound
            and self.allow_invalid_concat == other.allow_invalid_concat
        )

    def __hash__(self):
        return hash((type(self), self.expr, self.bound, self.allow_invalid_concat))

    def __repr__(self):
        return f"typeof {self.expr} <: {self.bound.to_string(exact=True)}"


class VarAssign(Constraint):
    def __init__(
        self,
        lval: VarRef,
        rval: Expression,
        *,
        is_potential: bool = False,
    ):
        self.lval = lval
        self.rval = rval
        self.is_potential = is_potential

    def __eq__(self, other):
        return (
            isinstance(other, VarAssign)
            and self.lval == other.lval
            and self.rval == other.rval
            and self.is_potential == other.is_potential
        )

    def __hash__(self):
        return hash((type(self), self.lval, self.rval, self.is_potential))

    def __repr__(self):
        potential_mark = "?" if self.is_potential else ""
        return f"{self.lval} :={potential_mark} {self.rval.to_string()}"


class ListAddElems(Constraint):
    def __init__(self, list_var_ref: VarRef, elements_expr: ExprList):
        self.list_var_ref = list_var_ref
        self.elements_expr = elements_expr

    def __eq__(self, other):
        return (
            isinstance(other, ListAddElems)
            and self.list_var_ref == other.list_var_ref
            and self.elements_expr == other.elements_expr
        )

    def __hash__(self):
        return hash((type(self), self.list_var_ref, self.elements_expr))

    def __repr__(self):
        return f"add elements {self.elements_expr} to list {self.list_var_ref}"


class GetListElem(Constraint):
    def __init__(
        self, elem_var_ref: VarRef, list_expr: Expression, elem_assign_stmt: Statement
    ):
        self.elem_var_ref = elem_var_ref
        self.list_expr = list_expr
        self.elem_assign_stmt = elem_assign_stmt

    def __eq__(self, other):
        return (
            isinstance(other, GetListElem)
            and self.elem_var_ref == other.elem_var_ref
            and self.list_expr == other.list_expr
            and self.elem_assign_stmt == other.elem_assign_stmt
        )

    def __hash__(self):
        return hash(
            (type(self), self.elem_var_ref, self.list_expr, self.elem_assign_stmt)
        )

    def __repr__(self):
        return f"get element {self.elem_var_ref} from list {self.list_expr.to_string()} at {self.elem_assign_stmt}"


class VarRestore(Constraint):
    def __init__(self, var_ref: VarRef, before_stmt: Statement):
        self.var_ref = var_ref
        self.before_stmt = before_stmt

    def __eq__(self, other):
        return (
            isinstance(other, VarRestore)
            and self.var_ref == other.var_ref
            and self.before_stmt == other.before_stmt
        )

    def __hash__(self):
        return hash((type(self), self.var_ref, self.before_stmt))

    def __repr__(self):
        return f"restore {self.var_ref} to point before '{self.before_stmt}'"


class VarConcat(Constraint):
    def __init__(
        self,
        var_ref: VarRef,
        left_concat: Expression | None = None,
        right_concat: Expression | None = None,
    ):
        self.var_ref = var_ref
        self.left_concat = left_concat
        self.right_concat = right_concat

    def __eq__(self, other):
        return (
            isinstance(other, VarConcat)
            and self.var_ref == other.var_ref
            and self.left_concat == other.left_concat
            and self.right_concat == other.right_concat
        )

    def __hash__(self):
        return hash((type(self), self.var_ref, self.left_concat, self.right_concat))

    def __repr__(self):
        return f"concat {self.var_ref} with {self.left_concat.to_string() if self.left_concat else "no_left_concat"} and {self.right_concat.to_string() if self.right_concat else "no_right_concat"}"


class PathConstraint(Constraint):
    def __init__(self, path_var_ref: VarRef):
        self.path_var_ref = path_var_ref

    def __eq__(self, other):
        return (
            isinstance(other, PathConstraint)
            and self.path_var_ref == other.path_var_ref
        )

    def __hash__(self):
        return hash((type(self), self.path_var_ref))

    def __repr__(self):
        return f"PathConstraint({self.path_var_ref})"


class DeRefConstraint(Constraint):
    def __init__(self, expr: Expression, need_deref: DeRefType):
        self.expr = expr
        self.need_deref = need_deref

    def __eq__(self, other):
        return (
            isinstance(other, DeRefConstraint)
            and self.expr == other.expr
            and self.need_deref == other.need_deref
        )

    def __hash__(self):
        return hash((type(self), self.expr, self.need_deref))

    def __repr__(self):
        return f" {self.expr} needs deref: {self.need_deref}"
