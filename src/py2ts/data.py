"""Data structures used in the code generation process.

This module defines the data structures used to represent TypeScript types and
interfaces.
"""

from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from functools import total_ordering
from typing import TYPE_CHECKING, Any, Self

from .config import CONFIG

if TYPE_CHECKING:
    from types import UnionType


@total_ordering
class TypescriptPrimitive(Enum):
    """Represents a TypeScript primitive type."""

    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    NULL = "null"
    UNDEFINED = "undefined"
    UNKNOWN = "unknown"
    NEVER = "never"
    VOID = "void"
    UINT8ARRAY = "Uint8Array"
    DATE = "Date"
    ANY = "any"

    @classmethod
    def from_python_type(cls, py_type: type | UnionType) -> TypescriptPrimitive | None:
        """Convert a Python type to a corresponding TypeScript primitive type.

        Parameters
        ----------
        py_type : type
            The Python type to be converted.

        Returns
        -------
        TypescriptPrimitive | None
            The corresponding TypeScript primitive type, or `None` if no mapping exists.
        """
        type_map: dict = {
            str: TypescriptPrimitive.STRING,
            int: TypescriptPrimitive.NUMBER,
            float: TypescriptPrimitive.NUMBER,
            bool: TypescriptPrimitive.BOOLEAN,
            bytes: TypescriptPrimitive.UINT8ARRAY,
            Any: TypescriptPrimitive.ANY,
            datetime: TypescriptPrimitive.DATE,
        }

        if CONFIG.none_as_null:
            type_map[type(None)] = TypescriptPrimitive.NULL
            type_map[None] = TypescriptPrimitive.NULL
        else:
            type_map[type(None)] = TypescriptPrimitive.UNDEFINED
            type_map[None] = TypescriptPrimitive.UNDEFINED

        if CONFIG.any_as_unknown:
            type_map[Any] = TypescriptPrimitive.UNKNOWN
        else:
            type_map[Any] = TypescriptPrimitive.ANY

        return type_map.get(py_type)

    def __lt__(self, other: TypescriptPrimitive) -> bool:
        """Return whether the current primitive type is less than the other."""
        return self.value < other.value


# ---------------------------------------------------------------------------- #
#                                  Primitive types                             #
# ---------------------------------------------------------------------------- #


def _elements_to_names(
    elements: Sequence[TypescriptType] | set[TypescriptType] | Sequence[str] | set[str],
    sort: bool = True,
) -> list[str]:
    strs: list[str] = []
    for t in elements:
        if _is_dropped_empty_interface(t):
            strs.append("object")
        # References with type arguments render the full instantiation
        # (e.g. Resource<A, T> instead of just Resource)
        elif isinstance(t, TSInterfaceRef) and t.type_args:
            strs.append(str(t))
        elif isinstance(t, TSComplex):
            strs.append(t.name)
        else:
            strs.append(str(t))

    if sort:
        return sorted(strs)
    else:
        return strs


@total_ordering
@dataclass(kw_only=True)
class TypescriptType(ABC):
    """Represents a TypeScript type."""

    not_required: bool = False
    comment: str | None = None

    @abstractmethod
    def __str__(self) -> str:
        """Return a string representation of the type for use in the generated code."""
        pass

    @abstractmethod
    def __hash__(self) -> int:
        """Return a hash value for the type."""
        pass

    def referenced_types(self) -> set[TypescriptType]:
        """Get all TypeScript types required for the current type.

        This method should gather all the necessary types and dependencies
        related to the current type, aiding in understanding and organizing
        generated code where multiple type inter-dependencies exist.
        """
        return set()

    def __lt__(self, other: TypescriptType) -> bool:
        """Return whether the current type is less than the other."""
        return str(self) < str(other)


@dataclass
class TSPrimitiveType(TypescriptType):
    """Represents a TypeScript primitive type.

    Example:
    string
    number
    boolean
    """

    type: TypescriptPrimitive

    def __str__(self) -> str:
        """Return a string representation of the primitive type.

        For use in the generated code.
        """
        return self.type.value

    def __hash__(self) -> int:
        """Return a hash value for the primitive type."""
        return self.type.__hash__()


def _ts_literal_value(value: Any) -> str:
    """Render a Python value as a TypeScript literal.

    Strings are quoted (and escaped), booleans render as ``true``/``false``,
    numbers as numeric literals and ``None`` depending on the ``none_as_null``
    config. Enum members render as the literal of their value.

    Raises
    ------
    ValueError
        If the value has no TypeScript literal representation (e.g. ``bytes``).
    """
    if isinstance(value, Enum):
        # Also covers IntEnum/StrEnum members, which are int/str subclasses
        return _ts_literal_value(value.value)
    # bool has to be checked before int, since bool is a subclass of int
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null" if CONFIG.none_as_null else "undefined"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)

    raise ValueError(
        f"Unsupported literal value {value!r} of type {type(value).__name__}: "
        "it has no TypeScript literal representation."
    )


@dataclass(eq=False)
class TSLiteralType(TypescriptType):
    """Represents a TypeScript literal type.

    Example:
    "foo"
    42
    true
    """

    value: Any

    def __str__(self) -> str:
        """Return a string representation of the literal type.

        For use in the generated code.
        """
        return _ts_literal_value(self.value)

    def __eq__(self, other: object) -> bool:
        """Return whether the literal is equal to the other.

        The value type is part of the comparison, because Python considers
        ``True == 1`` while ``true`` and ``1`` are distinct TypeScript literals.
        """
        if not isinstance(other, TSLiteralType):
            return NotImplemented
        return type(self.value) is type(other.value) and self.value == other.value

    def __hash__(self) -> int:
        """Return a hash value for the literal type."""
        return hash((type(self.value), self.value))


@dataclass
class TSTypeParameterRef(TypescriptType):
    """Represents a reference to a type parameter of a generic interface.

    Example:
    T
    """

    name: str

    def __str__(self) -> str:
        """Return a string representation of the type parameter reference."""
        return self.name

    def __hash__(self) -> int:
        """Return a hash value for the type parameter reference."""
        return hash(self.name)


# ---------------------------------------------------------------------------- #
#                                 Derived Types                                #
# ---------------------------------------------------------------------------- #


@dataclass
class DerivedType(TypescriptType, ABC):
    """Represents a TypeScript derived type.

    This is an abstract class that is used as a base class for more complex types
    such as arrays, tuples, unions and dicts.
    """

    elements: set[TypescriptType] | TypescriptType | Sequence[TypescriptType]

    def __hash__(self) -> int:
        """Return a hash value for the derived type."""
        if isinstance(self.elements, set) or isinstance(self.elements, Sequence):
            return hash(frozenset(self.elements))
        else:
            return hash(self.elements)

    def __iter__(self) -> Iterator[TypescriptType]:
        """Return an iterator over the elements of the derived type."""
        if isinstance(self.elements, set):
            yield from self.elements
        elif isinstance(self.elements, Sequence):
            yield from self.elements
        else:
            yield self.elements

    def __len__(self) -> int:
        """Return the number of elements in the derived type."""
        if isinstance(self.elements, set):
            return len(self.elements)
        return 1

    def referenced_types(self) -> set[TypescriptType]:
        """Get all TypeScript types required for the current type.

        This method should gather all the necessary types and dependencies
        related to the current type, aiding in understanding and organizing
        generated code where multiple type inter-dependencies exist.
        """
        types: set[TypescriptType] = set()
        for t in self:
            types |= t.referenced_types()
        return types


@dataclass
class TSUnionType(DerivedType):
    """Represents a TypeScript union type.

    Example:
    string | number
    string | number | boolean
    """

    def __str__(self) -> str:
        """Return a string representation of the union type.

        For use in the generated code.
        """
        strs = []
        for t in self:
            if _is_dropped_empty_interface(t):
                strs.append("object")
            elif isinstance(t, TSInterface):
                strs.append(t.name)
            else:
                strs.append(str(t))

        return " | ".join(sorted(strs))

    def __hash__(self) -> int:
        """Return a hash value for the union type."""
        return super().__hash__()


@dataclass
class TSArrayType(DerivedType):
    """Represents a TypeScript array type.

    Example:
    Array<string>
    Array<number|string>
    """

    def __str__(self) -> str:
        """Return a string representation of the array type.

        For use in the generated code.
        """
        if isinstance(self.elements, set) or isinstance(self.elements, Sequence):
            raise NotImplementedError("Array of multiple types is not supported!")

        return f"Array<{_elements_to_names([self.elements])[0]}>"

    def __hash__(self) -> int:
        """Return a hash value for the array type."""
        return super().__hash__()


@dataclass
class TSTupleType(DerivedType):
    """Represents a TypeScript tuple type.

    Example:
    [string, number, boolean]
    """

    def __str__(self) -> str:
        """Return a string representation of the tuple type.

        For use in the generated code.
        """
        if isinstance(self.elements, set):
            e_names = _elements_to_names(self.elements)
        else:
            e_names = [str(self.elements)]

        return f"[{', '.join(e_names)}]"

    def __hash__(self) -> int:
        """Return a hash value for the array type."""
        return super().__hash__()


@dataclass
class TypescriptIntersectionType(DerivedType):
    """Represents a TypeScript intersection type.

    Note:
    Not really used in the code generation process. But in theory, it could be used to
    represent the intersection of two types, similar to the union type.

    Example:
    {"foo":number} & {"bar":string}
    """

    def __str__(self) -> str:
        """Return a string representation of the intersection type.

        For use in the generated code.
        """
        if isinstance(self.elements, set) or isinstance(self.elements, Sequence):
            e_names = _elements_to_names(self.elements)
        else:
            e_names = [str(self.elements)]

        return " & ".join(e_names)

    def __hash__(self) -> int:
        """Return a hash value for the array type."""
        return super().__hash__()


@dataclass
class TSRecordType(DerivedType):
    """Represents a TypeScript record type.

    Example:
    Record<string, number>
    """

    # elements = [key, value]

    def __init__(self, key: TypescriptType, value: TypescriptType) -> None:
        super().__init__(elements=[key, value])

    def __str__(self) -> str:
        """Return a string representation of the record type.

        For use in the generated code.
        """
        if isinstance(self.elements, set) or isinstance(self.elements, Sequence):
            e_names = _elements_to_names(self.elements, False)
        else:
            e_names = [str(self.elements)]

        return f"Record<{', '.join(e_names)}>"

    def __hash__(self) -> int:
        """Return a hash value for the array type."""
        return super().__hash__()


# ---------------------------------------------------------------------------- #
#                                 complex types                                #
# ---------------------------------------------------------------------------- #


@dataclass
class TSComplex(TypescriptType, ABC):
    """Represents a TypeScript complex type.

    This is an abstract class that is used as a base class for more complex types
    such as interfaces and enums.

    We assume the name is unique for each complex type therefore we use it as the hash.
    """

    name: str

    def __str__(self) -> str:
        """Return the name of the complex type."""
        return self.name

    def __hash__(self) -> int:
        """Return a hash value for the complex type."""
        return hash(self.name)

    def exclude(self, exclude: set[str]) -> Self:
        """Exclude fields from the type.

        Parameters
        ----------
        exclude : set[str]
            A set of field names to exclude from the TypeScript interface.

        Returns
        -------
        TypescriptType
            The modified type with the excluded fields.
        """
        return self


@dataclass
class TSEnumType(TSComplex):
    """Represents a TypeScript enum type."""

    elements: dict[str, str | int | float | bool]

    def __str__(self) -> str:
        """Return a string representation of the enum for use in the generated code.

        This method is used to generate the full enum definition.
        """
        prefix = "export " if CONFIG.export_interfaces else ""
        enum_str = f"{prefix}enum {self.name} {{\n"

        for key, value in self.elements.items():
            if isinstance(value, str):
                enum_str += f"{CONFIG.tab}{key} = '{value}',\n"
            elif isinstance(value, (bool, int, float)):
                # bool has to be handled by _ts_literal_value, since bool is a
                # subclass of int and would otherwise render as False/True
                enum_str += f"{CONFIG.tab}{key} = {_ts_literal_value(value)},\n"
            else:
                raise ValueError(f"Invalid value for enum: {value}")
        enum_str += "}"

        return enum_str

    def __hash__(self) -> int:
        """Return a hash value for the array type."""
        return super().__hash__()

    def exclude(self, exclude: set[str]) -> TSEnumType:
        """Exclude fields from the enum type.

        Parameters
        ----------
        exclude : set[str]
            A set of field names to exclude from the TypeScript enum.

        Returns
        -------
        TypescriptType
            The modified enum type with the excluded fields.
        """
        new_elements = {k: v for k, v in self.elements.items() if k not in exclude}
        return TSEnumType(name=self.name, elements=new_elements)


@dataclass
class TSInterfaceRef(TSComplex):
    """Represents a TypeScript interface reference.

    References to instantiated generics carry their generic type arguments
    (e.g. ``Resource<A, T>``). The ``definition`` points to the generic
    interface or enum definition the reference instantiates, if known.
    """

    type_args: tuple[TypescriptType, ...] = ()
    definition: TSComplex | None = field(default=None, compare=False)

    def __str__(self) -> str:
        """Return a string representation of the interface reference."""
        if _is_dropped_empty_interface(self):
            return "object"
        if not self.type_args:
            return self.name
        return (
            f"{self.name}<{', '.join(_elements_to_names(self.type_args, sort=False))}>"
        )

    def __hash__(self) -> int:
        """Return a hash value for the interface reference.

        Includes the type arguments so that distinct instantiations hash
        differently. The definition is not part of the hash (compare=False).
        """
        return hash((self.name, self.type_args))


@dataclass
class TSInterface(TSComplex):
    """Represents a TypeScript interface."""

    name: str

    # If string the element is a nested interface reference (if recursive)
    elements: dict[str, TypescriptType | TSInterface | TSEnumType]

    inheritance: TypescriptType | None = None

    # Type parameters of the interface (e.g. ("A", "T") for Resource<A, T>)
    type_params: tuple[str, ...] = ()

    # Bounds of the type parameters (e.g. {"T": string} renders T extends string)
    type_param_bounds: dict[str, TypescriptType] = field(default_factory=dict)

    def _type_params_str(self) -> str:
        """Render the type parameter list (e.g. ``<A, T extends string = string>``)."""
        if not self.type_params:
            return ""
        params = []
        for p in self.type_params:
            if bound := self.type_param_bounds.get(p):
                bound_str = _elements_to_names([bound], sort=False)[0]
                params.append(f"{p} extends {bound_str} = {bound_str}")
            else:
                default = "unknown" if CONFIG.any_as_unknown else "any"
                params.append(f"{p} = {default}")
        return f"<{', '.join(params)}>"

    def __str__(self) -> str:
        """Return a string representation of the interface.

        This does not include nested interfaces or enums, you may need to add them
        manually.
        """
        if _is_dropped_empty_interface(self):
            return "object"

        prefix = "export " if CONFIG.export_interfaces else ""

        # Edge case: empty interface with inheritance
        if len(self.elements) == 0 and self.inheritance is not None:
            return (
                f"{prefix}type {self.name}{self._type_params_str()} = "
                f"{self._inheritance_str()};\n"
            )

        if (
            CONFIG.empty_interface_mode == "alias"
            and len(self.elements) == 0
            and self.inheritance is None
        ):
            return f"{prefix}type {self.name}{self._type_params_str()} = object;\n"

        interface_str = f"{prefix}interface {self.name}{self._type_params_str()}"
        if self.inheritance is not None:
            interface_str += f" extends {self._inheritance_str()}"
        interface_str += " {\n"

        for key, value in self.elements.items():
            a = key

            if not isinstance(value, str) and value.not_required:
                a += "?"
            b = _elements_to_names([value])[0]

            # add the type to the interface
            interface_str += f"{CONFIG.tab}{a}: {b};\n"

        interface_str += "}"

        return interface_str

    def full_str(self) -> str:
        """Return a string representation of the interface.

        Including nested interfaces and enums.
        """
        this_interface_str = str(self)

        refs = list(self.elements.values())
        if self.inheritance is not None:
            refs.append(self.inheritance)
        # Bounds can reference other interfaces (e.g. C extends Content); the
        # definitions are needed to render the full output.
        refs.extend(self.type_param_bounds.values())

        this_interface_str = (
            ts_reference_str(sorted(refs), ignore=[self]) + this_interface_str
        )

        return this_interface_str

    def __hash__(self) -> int:
        """Return a hash value for the array type."""
        return super().__hash__()

    def _inheritance_str(self) -> str:
        """Return the inheritance rendered as a reference (with type arguments)."""
        assert self.inheritance is not None
        return _elements_to_names([self.inheritance], sort=False)[0]

    def referenced_types(self) -> set[TypescriptType]:
        """Get all TypeScript types required for the current type.

        This method should gather all the necessary types and dependencies
        related to the current type, aiding in understanding and organizing
        generated code where multiple type inter-dependencies exist.
        """
        types: set[TypescriptType] = set()
        for t in sorted(self.elements.values()):
            types |= t.referenced_types()
        return types

    def exclude(self, exclude: set[str]) -> TSInterface:
        """Exclude fields from the enum type.

        Parameters
        ----------
        exclude : set[str]
            A set of field names to exclude from the TypeScript enum.

        Returns
        -------
        TypescriptType
            The modified enum type with the excluded fields.
        """
        return TSInterface(
            name=self.name,
            elements={k: v for k, v in self.elements.items() if k not in exclude},
            inheritance=(
                self.inheritance.exclude(exclude)
                if isinstance(self.inheritance, TSComplex)
                else self.inheritance
            ),
            type_params=self.type_params,
            type_param_bounds=self.type_param_bounds,
        )


def is_empty(i: TSInterface | TSInterfaceRef) -> bool:
    """Whether a base is an empty marker interface to be skipped.

    Handles both the interface itself and the definition behind a
    reference (the recursion cache returns references). An empty
    interface with an inheritance is a type alias, not a marker.
    """
    if isinstance(i, TSInterface):
        return len(i.elements) == 0 and i.inheritance is None
    definition = i.definition
    return (
        isinstance(definition, TSInterface)
        and len(definition.elements) == 0
        and definition.inheritance is None
    )


def _is_dropped_empty_interface(t: object) -> bool:
    """Whether ``t`` is an empty interface omitted by the configuration."""
    return (
        CONFIG.empty_interface_mode == "object"
        and isinstance(t, (TSInterface, TSInterfaceRef))
        and is_empty(t)
    )


def ts_reference_str(elements: Iterable[TypescriptType], ignore=[]) -> str:
    """Return a string representation of all interfaces and enums.

    Resolves nested types and returns a string representation of all interfaces and
    enums in the elements.

    Can be used to create the typescript definitions as strings when generating code.

    Parameters
    ----------
    elements : Iterable[TypescriptType]
        The elements to be resolved.
    ignore : List[TypescriptType], optional
        A list of types to ignore, by default [].

    Returns
    -------
    str
        The string representation of all interfaces and enums in the elements.
    """
    if not all([isinstance(e, (TypescriptType)) for e in elements]):
        raise ValueError("All elements must be of type TypescriptType")

    if not elements:
        return ""

    top_level = tuple(elements)
    visited = set(ignore)
    full_str = ""

    def parse_elements(element: TypescriptType):
        """Recursively get all elements and add them to the string."""
        nonlocal full_str
        nonlocal visited

        # Early exit if already visited
        if element in visited:
            return

        if isinstance(element, TSInterface):
            if _is_dropped_empty_interface(element):
                visited.add(element)
                return
            # Interfaces are identified by name: skip if a same-named
            # interface was already emitted (e.g. the definition attached to
            # a reference when an excluded copy is already present).
            if any(
                isinstance(x, TSInterface) and x.name == element.name for x in visited
            ):
                return
            full_str = f"{element}\n\n{full_str}"
            visited.add(element)

            for key, value in element.elements.items():
                parse_elements(value)

            for bound in element.type_param_bounds.values():
                parse_elements(bound)

            if element.inheritance is not None:
                parse_elements(element.inheritance)

        elif isinstance(element, TSEnumType):
            full_str = f"{element}\n\n{full_str}"
            visited.add(element)

        elif isinstance(element, TSInterfaceRef):
            visited.add(element)
            if element.definition is not None and not any(
                isinstance(x, (TSInterface, TSEnumType))
                and x.name == element.definition.name
                for x in (*visited, *top_level)
            ):
                # A same-named definition among the top-level elements (or
                # already visited, e.g. an excluded copy of a recursive
                # interface) takes precedence over the definition attached
                # to this reference.
                parse_elements(element.definition)
            for arg in element.type_args:
                parse_elements(arg)

        elif isinstance(element, DerivedType):
            elements = list(element.__iter__())
            for ele in sorted(elements):
                if element in visited:
                    continue

                parse_elements(ele)
                visited.add(ele)
        else:
            visited.add(element)

    for element in sorted(elements):
        parse_elements(element)

    return full_str
