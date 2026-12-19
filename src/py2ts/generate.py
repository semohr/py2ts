from __future__ import annotations

import ast
import enum
import importlib.util
import inspect
import logging
import sys
from abc import ABC
from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import is_dataclass
from types import UnionType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    Literal,
    NotRequired,
    TypeVar,
    Union,
    cast,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from .config import CONFIG
from .data import (
    DerivedType,
    TSArrayType,
    TSComplex,
    TSEnumType,
    TSInterface,
    TSInterfaceRef,
    TSLiteralType,
    TSPrimitiveType,
    TSRecordType,
    TSTupleType,
    TSTypeParameterRef,
    TSUnionType,
    TypescriptPrimitive,
    TypescriptType,
)
from .type_aliases import (
    TypeAliasLike,
    convert_type_alias,
    generic_alias,
    is_generic_alias,
    is_type_alias,
)

if TYPE_CHECKING:
    from py2ts.config import MinimalConfig

log = logging.getLogger("py2ts")


# Maps a converted class or PEP 695 alias to its TSInterface. Used to prevent
# infinite recursion when generating recursive types and to resolve recursive
# references to the same (generic) definition.
interfaces: dict[type | TypeAliasLike, TSInterface] = {}


# Type of a Python type that can be converted to a TypeScript type.
PyType = type | UnionType | TypeAliasLike


def generate_ts(py_type: PyType, config: MinimalConfig | None = None) -> TypescriptType:
    """
    Convert a Python type to a TypeScript type.

    This function is the main entry point for converting Python types to
    TypeScript types.
    It will recursively convert the type and its arguments to TypeScript types.
    The returned
    TypeScript type will be a tree of TypeScript types that represent the provided
    Python type.

    Parameters
    ----------
    py_type : Type | UnionType
        The Python type to convert to a TypeScript type.
    config : MinimalConfig, optional
        A dictionary with configuration options. If given, will reset all defaults!

    Returns
    -------
    TypescriptType
        The TypeScript type that corresponds to the provided Python type.
    """
    # Reset config
    if config:
        CONFIG.reset()
        CONFIG.override(config)

    # Reset recursion tracking
    global interfaces
    interfaces.clear()

    result = _generate_ts(py_type)

    # A bare generic class is referenced without trailing type arguments
    # (the definition's type parameter defaults apply); at the root the
    # definition is returned.
    if (
        inspect.isclass(py_type)
        and _type_parameters(py_type)
        and isinstance(result, TSInterfaceRef)
        and isinstance(result.definition, TSInterface)
    ):
        return result.definition
    return result


def _generate_ts(
    py_type: PyType,
    context: frozenset[str] = frozenset(),
    *,
    detect_alias: bool = True,
) -> TypescriptType:
    """Help function to generate_ts.

    ``context`` holds the names of the type parameters in scope (i.e. the
    type parameters of the generic class currently being converted). TypeVars
    matching a name in the context are converted to references to the type
    parameter (``T``) instead of falling back to ``Any``.

    This does not reset visited nodes which resolve
    the recursion. There might be a better way to solve
    this than recursion but it works for now.
    """
    global interfaces

    # Type Aliases are not too well integrated. Depending on python version and if one
    # uses typing_extensions or not, the type alias might be a class or a
    # typing._SpecialForm. Ah well. We have quite a bit of logic here to resole this now
    if is_type_alias(py_type):
        return convert_type_alias(py_type, context)

    # Old-style generic aliases, e.g. `ItemResource = Resource[Item, "item"]`.
    # These are parametrized typing objects without their own __name__, so the
    # alias name is resolved from the module that binds the object.
    if detect_alias and is_generic_alias(py_type):
        return generic_alias(py_type, context)

    # Pydantic materializes parametrized generic models as real classes
    # (e.g. ResourceIdentifier[T_I]). Convert them to a reference to their
    # origin class carrying the type arguments (e.g. ResourceIdentifier<T_I>).
    pydantic_metadata = getattr(py_type, "__pydantic_generic_metadata__", None)
    if pydantic_metadata is not None and pydantic_metadata["origin"] is not None:
        origin = pydantic_metadata["origin"]
        args = pydantic_metadata.get("args") or ()
        if args:
            target = interfaces.get(origin)
            if target is None:
                converted = _generate_ts(origin, context)
                if isinstance(converted, TSInterfaceRef):
                    # The origin resolved to a self-instantiation (its type
                    # parameters happen to be in scope). The materialized
                    # class carries the real type arguments in ``args``, so
                    # reuse only the definition and rebuild the reference
                    # from ``args`` below.
                    assert isinstance(converted.definition, TSInterface)
                    target = converted.definition
                else:
                    assert isinstance(converted, TSInterface)
                    target = converted
            return _instantiate(
                target, tuple(_generate_ts(a, context) for a in args), context
            )
        py_type = origin

    # Pydantic collapses instantiations with the model's own type parameters
    # to the identity class (e.g. ResourceIdentifier[T_I] == ResourceIdentifier
    # in pydantic >= 2.12), losing the arguments. Recover them when all
    # parameters are type parameters of the enclosing generic class.
    if pydantic_metadata is not None and pydantic_metadata["origin"] is None:
        params = pydantic_metadata.get("parameters") or ()
        param_names = tuple(getattr(p, "__name__", str(p)) for p in params)
        if param_names and all(n in context for n in param_names):
            definition = interfaces.get(cast("type", py_type))
            if definition is None:
                definition = _classlike_to_ts(cast("type", py_type))
            return _instantiate(
                definition,
                tuple(TSTypeParameterRef(n) for n in param_names),
                context,
            )

    is_enum = isinstance(py_type, type) and issubclass(py_type, enum.Enum)

    if is_dataclass(py_type) or is_typeddict(py_type):
        if py_type in interfaces:
            return _interface_ref(cast("type", py_type), context)
        definition = _classlike_to_ts(cast("type", py_type))
        # A bare generic class is referenced without trailing type arguments;
        # its definition is still available via ``full_str``/``generate_ts``.
        if definition.type_params:
            return _instantiate(definition, (), context)
        return definition
    elif is_enum:
        return _enum_to_ts(cast("type", py_type))
    elif _is_dict(py_type):
        return _dict_to_ts(cast("type[dict]", py_type), context)
    else:
        return _basic_to_ts(py_type, context)


def _dict_to_ts(
    py_type: type[dict], context: frozenset[str] = frozenset()
) -> TSRecordType:
    args = list(get_args(py_type))
    if len(args) != 2:
        # Bare dict has no type arguments
        while len(args) < 2:
            args.append(Any)

    key_type, value_type = args

    return TSRecordType(
        _generate_ts(key_type, context), _generate_ts(value_type, context)
    )


def _type_parameters(py_type: PyType) -> tuple[tuple[str, type | None], ...]:
    """Type parameters of a generic class or alias as ``(name, bound)`` pairs."""
    metadata = getattr(py_type, "__pydantic_generic_metadata__", None)
    if metadata is not None and metadata.get("parameters"):
        params = metadata["parameters"]
    else:
        params = (
            getattr(py_type, "__parameters__", ())
            or getattr(py_type, "__type_params__", ())
            or ()
        )
    return tuple(
        (getattr(p, "__name__", str(p)), getattr(p, "__bound__", None)) for p in params
    )


def _has_type_param_ref(t: TypescriptType) -> bool:
    """Return whether a type references a type parameter (e.g. ``T``)."""
    if isinstance(t, TSTypeParameterRef):
        return True
    if isinstance(t, TSInterfaceRef):
        return any(_has_type_param_ref(a) for a in t.type_args)
    if isinstance(t, DerivedType):
        return any(_has_type_param_ref(e) for e in t)
    return False


def _fallback_arg(name: str, definition: TSInterface) -> TypescriptType:
    """Build a fallback argument; unresolved constraints use the configured default."""
    bound = definition.type_param_bounds.get(name)
    if bound is None or _has_type_param_ref(bound):
        return _generate_ts(Any)  # type: ignore[arg-type]
    return bound


def _instantiate(
    definition: TSInterface,
    args: Sequence[TypescriptType],
    context: frozenset[str],
) -> TSInterfaceRef:
    """Build a reference to a generic interface.

    Explicit ``args`` are followed by the definition's remaining type
    parameters: references when their name is in scope (e.g. ``Node<T>``
    inside ``Node``) and fallbacks otherwise. Trailing fallbacks are omitted
    because definitions declare defaults for their type parameters, so
    ``Resource<unknown, string>`` renders as bare ``Resource``.
    """
    type_args = list(args)
    last_ref = len(args) - 1
    for name in definition.type_params[len(args) :]:
        if name in context:
            type_args.append(TSTypeParameterRef(name))
            last_ref = len(type_args) - 1
        else:
            type_args.append(_fallback_arg(name, definition))
    # Trailing fallbacks are unnecessary: the definition's type parameter
    # defaults provide the same values.
    del type_args[last_ref + 1 :]
    return TSInterfaceRef(
        definition.name, type_args=tuple(type_args), definition=definition
    )


def _interface_ref(
    py_type: type, context: frozenset[str] = frozenset()
) -> TSInterfaceRef:
    """Build a reference to an already converted interface.

    Carries the type parameters of the generic definition as type arguments
    (e.g. ``Node<T>``) and points back at the definition. Parameters that are
    not in scope are covered by the definition's type parameter defaults or
    filled with a fallback when a later argument requires them.
    """
    return _instantiate(interfaces[py_type], (), context)


def _generic_args(py_type: type, base: type) -> tuple | None:
    """Type arguments used to instantiate ``base`` in ``py_type``, if any.

    Returns ``None`` if the base is not parametrized. Handles plain typing
    aliases (``Resource[str, str]`` in ``__orig_bases__``) as well as pydantic
    materialized classes (which carry their arguments in
    ``__pydantic_generic_metadata__``).

    Pydantic materializes a base parametrized with the subclass's own type
    parameters (e.g. ``Resource[A, T]`` inside ``RelResource[A, T, T_I]``) as
    the identity class, losing the arguments. In that case the arguments are
    the subclass's leading parameters.
    """
    metadata = getattr(base, "__pydantic_generic_metadata__", None)
    if metadata is not None and metadata.get("args"):
        return tuple(metadata["args"])

    for orig in getattr(py_type, "__orig_bases__", ()):
        if get_origin(orig) is base:
            args = get_args(orig)
            return tuple(args) if args else None

    if metadata is not None and metadata.get("parameters"):
        base_params = metadata["parameters"]
        sub_params = getattr(py_type, "__parameters__", ()) or ()
        base_names = tuple(getattr(p, "__name__", str(p)) for p in base_params)
        sub_names = tuple(getattr(p, "__name__", str(p)) for p in sub_params)
        if base_names and len(sub_params) >= len(base_params):
            if sub_names[: len(base_params)] == base_names:
                return tuple(sub_params[: len(base_params)])
    return None


def _classlike_to_ts(py_type: type) -> TSInterface:
    hints = _get_type_hints_no_inheritance(py_type)
    if hasattr(py_type, "__name__"):
        name = py_type.__name__  # type: ignore
    else:
        name = "Anonymous"

    params = _type_parameters(py_type)
    type_params = tuple(param_name for param_name, _ in params)
    context = frozenset(type_params)
    type_param_bounds: dict[str, TypescriptType] = {}

    elements: dict[str, TypescriptType] = {}
    ts = TSInterface(
        name,
        elements,
        None,
        type_params,
        type_param_bounds=type_param_bounds,
    )
    # Register the interface before converting the bounds and fields so that
    # recursive references (e.g. Node[T]) resolve to this definition.
    interfaces[py_type] = ts

    # Bounds can reference generic classes (e.g. ``C = TypeVar("C",
    # bound=Content)``); they resolve to references (bare ``Content`` here,
    # relying on the definition's type parameter defaults).
    for param_name, bound in params:
        if bound is None:
            continue
        type_param_bounds[param_name] = _generate_ts(bound, context)

    # Pydantic fields with a default or default factory are optional.
    pydantic_fields = getattr(py_type, "model_fields", None)
    if not isinstance(pydantic_fields, dict):
        pydantic_fields = {}

    for n, v in hints.items():
        converted = _generate_ts(v, context)
        field = pydantic_fields.get(n)
        is_required = getattr(field, "is_required", None)
        if callable(is_required) and not is_required():
            converted.not_required = True
        elements[n] = converted

    # Check inheritance
    mro = inspect.getmro(py_type)
    valid_bases = []

    def _is_empty(i: TSInterface | TSInterfaceRef) -> bool:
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

    for base in mro[1:]:
        if base in (object, dict, ABC):
            continue
        i = _generate_ts(base, context)
        assert isinstance(i, (TSInterface, TSInterfaceRef)), (
            "Base class is not an interface but a primitive type."
        )
        if _is_empty(i):
            # Skip empty interfaces (e.g. Generic, typing.TypedDict markers)
            continue
        valid_bases.append((base, i))

    # Remove bases that are already inherited transitively through a more
    # derived base (e.g. a generic base class and the class it inherits from)
    valid_bases = [
        (base, i)
        for base, i in valid_bases
        if not any(
            issubclass(other, base) for other, _ in valid_bases if other is not base
        )
    ]
    mro_positions = {
        id(interfaces[base]): index
        for index, base in enumerate(mro)
        if base in interfaces
    }

    if len(valid_bases) == 1:
        base, i = valid_bases[0]
        ts.inheritance = _inheritance_ref(py_type, base, i, context)
    elif len(valid_bases) > 1:
        inherited: dict[str, tuple[int, TypescriptType]] = {}
        for base, i in valid_bases:
            ref = _inheritance_ref(py_type, base, i, context)
            _flatten_into(inherited, ref, mro_positions)
        # Own declarations override inherited fields.
        ts.elements = {
            **{name: field for name, (_, field) in inherited.items()},
            **ts.elements,
        }

    return ts


def _flatten_into(
    fields: dict[str, tuple[int, TypescriptType]],
    ref: TSInterfaceRef,
    mro_positions: dict[int, int],
) -> None:
    """Flatten a base into ``fields`` using the earliest declaring MRO class."""
    definition = ref.definition
    assert isinstance(definition, TSInterface)
    position = mro_positions[id(definition)]
    # ``_instantiate`` trims trailing defaults, so fill missing args from them.
    mapping = dict(zip(definition.type_params, ref.type_args))
    for name in definition.type_params[len(ref.type_args) :]:
        mapping[name] = _fallback_arg(name, definition)

    if definition.inheritance is not None:
        # Flatten ancestors first so inherited fields come before own fields.
        parent = _substitute_type_params(definition.inheritance, mapping)
        assert isinstance(parent, TSInterfaceRef)
        _flatten_into(fields, parent, mro_positions)
    for name, field in definition.elements.items():
        current = fields.get(name)
        if current is None or position < current[0]:
            fields[name] = (position, _substitute_type_params(field, mapping))


def _substitute_type_params(
    ts_type: TypescriptType, mapping: dict[str, TypescriptType]
) -> TypescriptType:
    """Replace type parameter references using ``mapping``.

    Containers are copied because base interface definitions stay cached.
    """
    if isinstance(ts_type, TSTypeParameterRef):
        replacement = mapping.get(ts_type.name)
        if replacement is None:
            return ts_type
        result = copy(replacement)
        result.not_required = ts_type.not_required
        result.comment = ts_type.comment or result.comment
        return result
    if isinstance(ts_type, TSInterfaceRef):
        result = copy(ts_type)
        result.type_args = tuple(
            _substitute_type_params(arg, mapping) for arg in ts_type.type_args
        )
        return result
    if isinstance(ts_type, DerivedType):
        result = copy(ts_type)
        elements = ts_type.elements
        if isinstance(elements, (set, Sequence)):
            mapped = [_substitute_type_params(e, mapping) for e in elements]
            result.elements = set(mapped) if isinstance(elements, set) else mapped
        else:
            result.elements = _substitute_type_params(elements, mapping)
        return result
    return ts_type


def _inheritance_ref(
    py_type: type,
    base: type,
    i: TSInterface | TSInterfaceRef,
    context: frozenset[str],
) -> TSInterfaceRef:
    """Build a reference to a base class.

    Carries type arguments if the base is parametrized; parameters that are
    not covered by the arguments are filled with the ones in scope or their
    fallback.
    """
    args = _generic_args(py_type, base)
    if args is not None:
        definition = i.definition if isinstance(i, TSInterfaceRef) else i
        assert isinstance(definition, TSInterface)
        return _instantiate(
            definition,
            tuple(_generate_ts(a, context) for a in args),
            context,
        )
    if isinstance(i, TSInterface):
        return TSInterfaceRef(i.name, definition=i)
    return i


def _enum_to_ts(py_type: type[enum.Enum]) -> TSEnumType:
    name = py_type.__name__

    # __members__ also contains aliases (equal values); TS enums have none
    elements = {k: m.value for k, m in py_type.__members__.items()}

    return TSEnumType(name, elements)


def _basic_to_ts(
    py_type: PyType, context: frozenset[str] = frozenset()
) -> TypescriptType:
    """Convert a basic Python type to a TypeScript type.

    This shouldn't be called directly. And is a helper function for convert_to_ts.
    It processes the basic types that do not need to be inspected further.

    See convert_to_ts for more information.
    """
    origin = get_origin(py_type)

    if origin is Annotated:
        return _annotated_to_ts(py_type, context)

    if origin in _wrapper_types():
        # If the type is just a wrapper type (e.g. sqlalchemy Mapped)
        return _generate_ts(get_args(py_type)[0], context)

    # Not Required
    if origin is NotRequired:
        arg = get_args(py_type)[0]  # Only has one argument
        inner = _generate_ts(arg, context)
        inner.not_required = True
        return inner

    # Union Type
    if origin is Union or origin is UnionType:
        args = get_args(py_type)
        return TSUnionType({_generate_ts(arg, context) for arg in args})

    # List/Sequence
    elif origin in (list, Sequence):
        arg = get_args(py_type)[0]  # Only has one argument
        return TSArrayType(_generate_ts(arg, context))

    # Tuple
    elif origin is tuple:
        args = get_args(py_type)
        return TSTupleType({_generate_ts(arg, context) for arg in args})

    # Literal
    elif origin is Literal:
        args = get_args(py_type)
        if len(args) == 1:
            return TSLiteralType(args[0])
        else:
            return TSUnionType({TSLiteralType(arg) for arg in args})

    # Primitive types
    primitive = TypescriptPrimitive.from_python_type(cast("type | UnionType", py_type))
    if primitive:
        return TSPrimitiveType(primitive)

    # Generic type parameters (TypeVar) resolve to the type parameter of the
    # enclosing generic class, if any. Unresolved TypeVars fall back to Any
    # (unknown by default)
    if isinstance(py_type, TypeVar):  # type: ignore[unreachable]
        if py_type.__name__ in context:  # type: ignore[unreachable]
            return TSTypeParameterRef(py_type.__name__)
        return _generate_ts(Any)

    # Parametrized generic class (e.g. Resource[str, str] or Node[T])
    # Note: a plain class like Generic itself has no args and must not be
    # treated as a parametrized reference.
    if inspect.isclass(origin) and get_args(py_type):
        target: TSComplex | None = interfaces.get(origin)
        if target is None:
            converted = _generate_ts(origin, context)
            if (
                isinstance(converted, TSInterfaceRef)
                and converted.definition is not None
            ):
                target = converted.definition
            elif isinstance(converted, TSInterface):
                target = converted
            else:
                raise NotImplementedError(
                    f"Conversion of type {py_type} is not yet implemented"
                )
        if isinstance(target, TSInterface):
            return _instantiate(
                target,
                tuple(_generate_ts(a, context) for a in get_args(py_type)),
                context,
            )
        raise NotImplementedError(
            f"Conversion of type {py_type} is not yet implemented"
        )

    # Generic classes
    if inspect.isclass(py_type):
        if py_type in interfaces:
            return _interface_ref(py_type, context)
        log.info(
            "Generic classes might not be converted correctly. Please use "
            "dataclasses or TypedDicts instead!"
        )
        definition = _classlike_to_ts(py_type)
        if definition.type_params:
            return _instantiate(definition, (), context)
        return definition

    else:
        raise NotImplementedError(
            f"Conversion of type {py_type} is not yet implemented"
        )


def _annotated_to_ts(
    py_type: PyType, context: frozenset[str] = frozenset()
) -> TypescriptType:
    """Convert an ``Annotated`` type, resolving Pydantic validator wire types."""
    inner, *metadata = get_args(py_type)
    wire_type = _validator_wire_type(metadata)
    if wire_type is None:
        return _generate_ts(inner, context)
    return _generate_ts(cast("PyType", wire_type), context)


def _validator_wire_type(metadata: Sequence[object]) -> object | None:
    """Resolve the input type of the outermost Pydantic validator, if any."""
    for meta in reversed(metadata):
        module = getattr(type(meta), "__module__", "")
        if not module.startswith("pydantic."):
            continue
        if not (hasattr(meta, "func") and hasattr(meta, "json_schema_input_type")):
            continue

        from pydantic_core import PydanticUndefined

        declared: object = getattr(meta, "json_schema_input_type")
        if declared is PydanticUndefined:
            declared = None
        candidates = (declared, _first_parameter_annotation(getattr(meta, "func")))
        for candidate in candidates:
            if candidate is not None and candidate is not Any:
                return candidate
        return declared
    return None


def _first_parameter_annotation(func: object) -> object | None:
    """Return the resolved annotation of a validator's first value parameter."""
    positional = (
        inspect.Parameter.POSITIONAL_ONLY,
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
    )
    callable_func = cast("Callable[..., object]", func)
    try:
        params = inspect.signature(callable_func).parameters.values()
    except (TypeError, ValueError):
        return None
    try:
        hints = get_type_hints(callable_func, include_extras=True)
    except (AttributeError, NameError, TypeError, ValueError):
        hints = {}

    param = next(
        (p for p in params if p.kind in positional and p.name not in ("cls", "self")),
        None,
    )
    if param is None:
        return None
    annotation: object = hints.get(param.name, param.annotation)
    if annotation is inspect.Parameter.empty or isinstance(annotation, str):
        return None
    return annotation


def _wrapper_types() -> list[Any]:
    # Unpack nested types (e.g. sqlalchemy Mapped)
    types: list[Any] = []
    if importlib.util.find_spec("sqlalchemy") is not None:
        from sqlalchemy.orm import Mapped

        types.append(Mapped)

    return types


def _is_dict(py_type: PyType) -> bool:
    return get_origin(py_type) is dict or py_type is dict


def _is_type_checking(node: ast.expr) -> bool:
    """Whether an ``if`` condition checks ``TYPE_CHECKING``."""
    if isinstance(node, ast.Name):
        return node.id == "TYPE_CHECKING"
    return isinstance(node, ast.Attribute) and node.attr == "TYPE_CHECKING"


def _type_checking_locals(cls: type) -> dict[str, Any]:
    """Evaluate top-level TYPE_CHECKING blocks from the class MRO's modules.

    Only plain ``if TYPE_CHECKING:`` or ``if typing.TYPE_CHECKING:`` tests are
    evaluated. Their code may have arbitrary side effects, including importing
    modules and defining names. Evaluation is best effort: failures are logged
    and ignored.
    """
    namespace: dict[str, Any] = {}
    module_names = dict.fromkeys(base.__module__ for base in cls.__mro__)
    for module_name in module_names:
        module = sys.modules.get(module_name)
        if module is None:
            continue
        try:
            source = inspect.getsource(module)
            # Cheap pre-filter: a module without the pattern cannot contain
            # a TYPE_CHECKING block, so skip parsing it.
            if "TYPE_CHECKING" not in source:
                continue
            tree = ast.parse(
                source,
                filename=getattr(module, "__file__", None) or module_name,
            )
        except (OSError, TypeError, SyntaxError):
            # Built-in, interactively defined, generated, or invalid source.
            continue
        for node in tree.body:
            if not (isinstance(node, ast.If) and _is_type_checking(node.test)):
                continue
            code = compile(
                ast.Module(body=node.body, type_ignores=[]),
                filename=getattr(module, "__file__", None) or "<type_checking>",
                mode="exec",
            )
            try:
                exec(code, module.__dict__, namespace)
            except Exception as exc:
                log.debug(
                    "Could not evaluate TYPE_CHECKING block in %s: %s",
                    module_name,
                    exc,
                    exc_info=True,
                )
    return namespace


def _is_class_var(annotation: object) -> bool:
    """Whether an annotation is ``ClassVar`` or ``ClassVar[T]``."""
    return annotation is ClassVar or get_origin(annotation) is ClassVar


def _get_type_hints_no_inheritance(cls: type) -> dict[str, Any]:
    """Get type hints for a class excluding inherited annotations.

    Excludes annotations inherited from parent classes and ``ClassVar``
    declarations, which are not data fields.
    """
    try:
        # Get type hints for the current class (including inherited ones)
        all_hints = get_type_hints(cls, include_extras=True)
    except NameError:
        # Retry with names that are only imported for type checkers, e.g.
        # inside `if TYPE_CHECKING:` blocks, and with the class's own PEP 695
        # type parameters: some Python 3.12 versions do not put them in
        # scope when resolving annotation strings, raising NameError.
        localns = {
            **_type_checking_locals(cls),
            **{p.__name__: p for p in getattr(cls, "__type_params__", ())},
        }
        all_hints = get_type_hints(cls, include_extras=True, localns=localns)

    # Get annotations defined directly in this class (not inherited)
    cls_annotations = inspect.get_annotations(cls) or {}

    # Filter to keep only data annotations defined in this class
    return {
        k: v
        for k, v in all_hints.items()
        if k in cls_annotations and not _is_class_var(v)
    }
