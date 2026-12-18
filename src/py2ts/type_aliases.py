"""Named type alias detection and conversion helpers."""

from __future__ import annotations

import importlib
import inspect
import sys
from types import UnionType
from typing import TYPE_CHECKING, Protocol, TypeVar, Union, cast, get_args, get_origin

from .data import TSInterface, TypescriptType

if TYPE_CHECKING:
    from .generate import PyType


class TypeAliasLike(Protocol):
    """Structural type for typing and typing_extensions TypeAliasType."""

    __name__: str
    __value__: object
    __type_params__: tuple[object, ...]


def _alias_classes() -> tuple[type, ...]:
    """Return available stdlib and typing_extensions TypeAliasType classes."""
    classes: list[type] = []
    for module_name in ("typing", "typing_extensions"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        alias_type = getattr(module, "TypeAliasType", None)
        if isinstance(alias_type, type) and alias_type not in classes:
            classes.append(alias_type)
    return tuple(classes)


_TYPE_ALIAS_CLASSES = _alias_classes()


def is_type_alias(py_type: PyType) -> bool:
    """Whether ``py_type`` is a bare or subscripted PEP 695 alias."""
    return isinstance(py_type, _TYPE_ALIAS_CLASSES) or isinstance(
        get_origin(py_type), _TYPE_ALIAS_CLASSES
    )


def convert_type_alias(py_type: PyType, context: frozenset[str]) -> TypescriptType:
    """Convert a bare or subscripted PEP 695 alias."""
    from .generate import _generate_ts

    if isinstance(py_type, _TYPE_ALIAS_CLASSES):
        return pep695_alias(cast("TypeAliasLike", py_type), None, context)
    alias = cast("TypeAliasLike", get_origin(py_type))
    args = tuple(
        _generate_ts(a, context) for a in cast("tuple[PyType, ...]", get_args(py_type))
    )
    return pep695_alias(alias, args, context)


def is_generic_alias(py_type: PyType) -> bool:
    """Whether ``py_type`` is a bound generic alias or materialized model."""
    metadata = getattr(py_type, "__pydantic_generic_metadata__", None)
    if metadata is not None and metadata.get("origin") is not None:
        return True
    origin = get_origin(py_type)
    return (
        inspect.isclass(origin)
        and origin not in (Union, UnionType)
        and bool(get_args(py_type))
    )


def binding_name(value: PyType) -> str | None:
    """Find the unique name bound to ``value`` in loaded modules."""
    generated = getattr(value, "__name__", None)
    found = {
        name
        for module in tuple(sys.modules.values())
        for name, bound in getattr(module, "__dict__", {}).items()
        if bound is value
        and isinstance(name, str)
        and name.isidentifier()
        and not name.startswith("__")
        and name != generated
    }
    return found.pop() if len(found) == 1 else None


def pep695_alias(
    alias: TypeAliasLike,
    type_args: tuple[TypescriptType, ...] | None,
    context: frozenset[str],
) -> TypescriptType:
    """Convert a PEP 695 type alias, with optional explicit type arguments."""
    from .generate import _generate_ts, _instantiate, _type_parameters, interfaces

    definition = interfaces.get(alias)
    if definition is None:
        params = _type_parameters(alias)
        seen = {name for name, _ in params}
        free: dict[str, TypeVar] = {}

        def collect(value: object) -> None:
            if isinstance(value, TypeVar):
                free.setdefault(value.__name__, value)
            else:
                for arg in get_args(value):
                    collect(arg)

        collect(alias.__value__)
        params += tuple(
            (name, getattr(free[name], "__bound__", None))
            for name in sorted(free.keys() - seen)
        )
        names = tuple(name for name, _ in params)
        definition = TSInterface(alias.__name__, {}, type_params=names)
        interfaces[alias] = definition
        convert_context = frozenset(names)
        try:
            definition.inheritance = _generate_ts(
                cast("PyType", alias.__value__),
                convert_context,
                detect_alias=False,
            )
            definition.type_param_bounds.update(
                {
                    name: _generate_ts(bound, convert_context)
                    for name, bound in params
                    if bound is not None
                }
            )
        except Exception:
            interfaces.pop(alias, None)
            raise
    if type_args is not None:
        return _instantiate(definition, type_args, context)
    if definition.inheritance is None or set(definition.type_params) & context:
        return _instantiate(definition, (), context)
    return definition


def generic_alias(py_type: PyType, context: frozenset[str]) -> TypescriptType:
    """Convert a parametrized alias, keeping its unique module binding name."""
    from .generate import _generate_ts, _has_type_param_ref, _type_parameters

    alias_name = binding_name(py_type)
    params = _type_parameters(py_type)
    names = tuple(name for name, _ in params)
    generic_name = (
        alias_name
        if alias_name is not None
        and names
        and not inspect.isclass(py_type)
        and not (set(names) & context)
        else None
    )
    result = _generate_ts(
        py_type,
        context | frozenset(names) if generic_name else context,
        detect_alias=False,
    )
    if generic_name is not None:
        bounds = {
            name: _generate_ts(bound, frozenset(names))
            for name, bound in params
            if bound is not None
        }
        return TSInterface(generic_name, {}, result, names, type_param_bounds=bounds)
    if alias_name is not None and not _has_type_param_ref(result):
        return TSInterface(alias_name, {}, inheritance=result)
    return result
