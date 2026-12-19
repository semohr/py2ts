# 📦 Changelog

All notable changes to this project will be documented in this file.

## [0.8.1]

### Added

- New `empty_interface_mode` config option with three modes: `"alias"` (default)
  emits `type Name = object`, `"interface"` keeps empty interfaces, and `"object"`
  omits empty interfaces and renders references as `object`.

## [0.8.0]

### Added

- Named generic type aliases are preserved as TypeScript `type` definitions, including
  [PEP 695](https://peps.python.org/pep-0695/) `type` aliases and
  `typing_extensions.TypeAliasType` on Python 3.11.
- Pydantic input validators in `Annotated` metadata now render the validator's wire
  type, declared through `json_schema_input_type` or derived from the first parameter
  annotation.

### Changed

- Python 3.10 is no longer supported. Python 3.11 is now the minimum required
  version, and Python 3.15 is supported.
- Removed the `typing-extensions` runtime dependency by using `typing.Self` and
  `typing.NotRequired` from the standard library.

### Fixed

- Pydantic fields with a default or default factory render as optional TypeScript
  properties ([#14](https://github.com/semohr/py2ts/issues/14)).
- Pydantic models with `ClassVar` annotations now convert without errors:
  `ClassVar` fields are skipped
  ([#13](https://github.com/semohr/py2ts/issues/13)).
- Multiple inheritance flattens the fields of all bases into one interface
  ([#13](https://github.com/semohr/py2ts/issues/13)).
- Literal values are rendered by their Python type instead of always being
  quoted: booleans become `true`/`false`, numbers stay numeric and `None` becomes
  `null`/`undefined`. `Literal["off", False]` now produces
  `"off" \| false` instead of `"off" \| "False"`
  ([#3](https://github.com/semohr/py2ts/issues/3)).
- Literal string values are escaped, so e.g. `Literal['say "hi"']` no longer
  generates invalid TypeScript.
- Enum members with boolean or float values are emitted as `true`/`false` and
  numeric literals instead of the invalid `False`/`ValueError`.
- Enum aliases (members whose value equals an earlier member's value, e.g.
  `False` next to `0`) are no longer missing from the generated enum.

### Documentation

- Read the Docs now installs the documentation dependencies with `uv sync` from
  the `docs` dependency group and respects `uv.lock`. The previous `pip` install
  requested a `docs` extra that did not exist, so the build failed with
  `No module named 'sphinx_copybutton'`.

## [0.7.3]

### Fixed

- A `TypeVar` bound to a generic class no longer produces an invalid
  TypeScript constraint. Generic interfaces declare defaults for their type
  parameters (`T = unknown`, `T extends string = string`), so out-of-scope
  references render as bare references (`R extends Resource`, `data: R`)
  instead of leaking the definition's parameter names or materializing
  `unknown`/`string` fallbacks.
- References to a generic interface always carry a valid type argument
  list, including bare references from non-generic classes and
  materialized pydantic/generic bases.
- Generic class fields keep their type parameters on Python 3.12.x, where
  `get_type_hints` resolves PEP 695 annotation strings to same-named
  module-level `TypeVar`s. Type parameter scoping matches by name, so
  fields like `data: R` are no longer emitted as `unknown`.

## [0.7.2]

### Fixed

- Types in `TYPE_CHECKING` blocks are now correctly emitted in the generated TypeScript
  code isntead of raising an ValueError.

## [0.7.1]

### Fixed

- Generic references in pydantic models no longer lose their type arguments when
  the referenced model's type parameter shares a name with a parameter of the
  enclosing generic class (e.g. `ResourceIdentifier[T_I]` was emitted as
  `ResourceIdentifier<T>`).
- `TSBuilder.save_file` opens the target file in write mode, so saving generated
  TypeScript to disk no longer fails.

## [0.7.0]

- Migrated the development environment and dependency management to uv.
- Enabled additional Ruff linting rules to improve code quality and consistency.
- Reformatted the codebase to comply with the updated Ruff configuration.
- Added support for generic types (TypeVars, bounded type parameters, parametrized
  references and generic inheritance), including pydantic generic models.

## [0.6.0]

- Added configuration options for indentation style (tabs vs spaces) and size. Use `CONFIG.indent_with_tabs` and `CONFIG.indent_size` to customize the output format of the generated TypeScript code.

## [0.5.0]

- Add any_as_unknown config option to use `unknown` instead of `any` for the `Any` type from Python. This is now the default behavior [#2](https://github.com/semohr/py2ts/issues/2).

## [0.4.1]

### Fixed

- Support for edge cases in TypeScript interface generation, specifically when an interface has no elements but inherits from another type. This ensures that the generated TypeScript code is valid and does not produce empty interfaces.

## [0.4.0]

### Added

- Support for excluding fields from TypeScript types using the `exclude` method. This only works for `TSComplex` types, such as `TSInterface`, `TSRecordType`, and `TSEnum`. The builder also now supports excluding fields when adding types.
- Added changelog :)

## [0.3.1]

### Fixed

- Resolved a small issue with wrapped `dict` types.
- Fixed import error.

## [0.3.0]

### Added

- Support for wrapper types, specifically `Mapped` from sqlalchemy.

## [0.2.1]

### Added

- Support for ABCs in inheritance.

### Fixed

- Minor issue with builder logic when using inherited types.

## [0.2.0]

### Added

- Support for class inheritance in type generation.

## [0.1.9]

### Added

- `datetime` type support.

## [0.1.6]

### Added

- Ordering support for TypeScript generic types.

### Fixed

- Incorrect ordering logic for record types.

## [0.1.4]

### Changed

- TypeScript types are now consistently ordered by name.

## [0.1.3]

### Changed

- `fullstr()` now ensures parent is always listed last.

## [0.1.2]

### Added

- Example for Flask/Quart response typing.

## [0.1.0]

### Added

- Initial support for `Record` types.

## [Unreleased - Pre 0.1.0]

### Added

- Full support for recursive types.
- Enum support, including nested dicts.
- Basic conversion of Python primitives to TypeScript.
- `__hash__` methods for `Record` and `Sequence` types.
- TypeScript `export` keyword support for cross-file usage.
- Py.typed marker for PEP 561 compliance.
- Small builder class to simplify TypeScript generation.
- Badges, docs, and contribution guides.
- GitHub workflows, ReadTheDocs integration, and pre-commit hooks.

### Changed

- Refactored base types into 3 categories.
- Renamed `convert` to `generate`.

### Fixed

- Compatibility fixes for Python 3.10.
- Hashing issue due to non-inherited methods.
- Inconsistent ordering behavior across Python versions.
- CI workflow issues with matrix and string casting.

Let me know if you'd like:

- This output as a `CHANGELOG.md` file
- GitHub diff links for each version
- A GitHub Action to generate this automatically with every tag push
