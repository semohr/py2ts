# Configuration

Options live on `py2ts.config.CONFIG`. Pass a dictionary to `generate_ts` to
override them for one call; the call resets to the defaults first.

| Option                 | Default   | Description                                          |
| ---------------------- | --------- | ---------------------------------------------------- |
| `none_as_null`         | `True`    | Render `None` as `null`; `False` uses `undefined`.   |
| `any_as_unknown`       | `True`    | Render `Any` as `unknown`; `False` uses `any`.       |
| `export_interfaces`    | `True`    | Prefix interfaces and enums with `export`.           |
| `empty_interface_mode` | `"alias"` | Output for classes and models without fields.        |
| `indent_with_tabs`     | `True`    | Indent with tabs; `False` uses spaces.               |
| `indent_size`          | `4`       | Spaces per level when `indent_with_tabs` is `False`. |

## Empty interfaces

`empty_interface_mode` controls classes and models with no fields:

- `"alias"` emits `export type Empty = object;` and uses `Empty` in references.
- `"interface"` emits `export interface Empty {}` and uses `Empty` in references.
- `"object"` omits the declaration and renders references as `object`.

Empty base classes never appear in `extends` clauses.

Given:

```python
class Empty:
    pass


class Holder:
    empty: Empty


class Derived(Empty):
    value: str
```

`"alias"` produces:

```ts
export type Empty = object;

export interface Holder {
  empty: Empty;
}
```

`"interface"` produces:

```ts
export interface Empty {}

export interface Holder {
  empty: Empty;
}
```

`"object"` produces:

```ts
export interface Holder {
  empty: object;
}
```

`Derived` from the example produces the same interface in every mode. The
empty base class is never emitted in an `extends` clause. In TS Markers
are not really a thing, so the empty base class is omitted entirely.

```ts
export interface Derived {
  value: string;
}
```
