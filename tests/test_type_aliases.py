"""Regression tests for named type aliases of generic types (issue #11)."""

import sys
import textwrap
import types
import typing
from enum import Enum
from typing import Generic, Literal, TypeVar

import pytest

from py2ts import generate_ts
from py2ts.builder import TSBuilder

A = TypeVar("A")
T = TypeVar("T", bound=str)
PEP695 = pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 requires 3.12+")


class ItemAttributes:
    title: str | None


class Resource(Generic[A, T]):
    type: T
    id: str
    attributes: A


ItemResource = Resource[ItemAttributes, Literal["item"]]
ResourceAlias = Resource[ItemAttributes, T]


class Wrapper(Generic[T]):
    res: ResourceAlias


def _module(monkeypatch, name: str, code: str, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(
        Enum=Enum, Generic=Generic, Literal=Literal, TypeVar=TypeVar, **attrs
    )
    if hasattr(typing, "TypeAliasType"):
        module.__dict__["TypeAliasType"] = typing.TypeAliasType
    monkeypatch.setitem(sys.modules, name, module)
    exec(textwrap.dedent(code), module.__dict__)
    return module


def test_typing_extensions_alias():
    ext = pytest.importorskip("typing_extensions")
    alias_type = getattr(ext, "TypeAliasType", None)
    if alias_type is None:
        pytest.skip("typing_extensions.TypeAliasType unavailable")
    alias = alias_type("ExtAlias", Resource[ItemAttributes, Literal["item"]])
    assert str(generate_ts(alias)).strip() == (
        'export type ExtAlias = Resource<ItemAttributes, "item">;'
    )


def test_plain_and_typing_generic_aliases():
    plain = 'export type ItemResource = Resource<ItemAttributes, "item">;'
    generic = (
        "export type ResourceAlias<T extends string = string> = "
        "Resource<ItemAttributes, T>;"
    )
    assert str(generate_ts(ItemResource)).strip() == plain
    assert plain in TSBuilder().add(ItemResource).to_str()
    assert str(generate_ts(ResourceAlias)).strip() == generic
    out = generate_ts(Wrapper).full_str()
    assert "res: Resource<ItemAttributes, T>;" in out
    assert "export type ResourceAlias" not in out


def test_alias_in_model_from_another_module(monkeypatch):
    module = _module(
        monkeypatch,
        "_py2ts_alias_model",
        """\
        class Attr:
            title: str | None
        ItemRes = Resource[Attr, Literal["item"]]
        class Holder:
            res: ItemRes
        """,
        Resource=Resource,
    )
    out = generate_ts(module.Holder).full_str()
    assert 'export type ItemRes = Resource<Attr, "item">;' in out
    assert "res: ItemRes;" in out


@PEP695
def test_pep695_aliases(monkeypatch):
    module = _module(
        monkeypatch,
        "_py2ts_pep695_aliases",
        """\
        T = TypeVar("T", bound=str)
        U = TypeVar("U")
        X = TypeVar("X")
        class One(Generic[T]):
            id: str
        type Tree = list[Tree]
        type Json = str | int | list[Json] | dict[str, Json]
        type A = list[B]
        type B = list[A]
        type Rec = list[Rec] | U
        class RecHolder(Generic[U]):
            x: Rec
        Alias = TypeAliasType("Alias", Resource[ItemAttributes, Literal["item"]])
        GenericAlias = TypeAliasType(
            "GenericAlias", Resource[ItemAttributes, X], type_params=(X,)
        )
        Strings = TypeAliasType("Strings", list[str])
        class Color(Enum):
            RED = 1
        ColorAlias = TypeAliasType("ColorAlias", Color)
        Captured = TypeAliasType("Captured", Resource[ItemAttributes, U])
        class Holder(Generic[U]):
            res: Captured
        Pair = TypeAliasType("Pair", tuple[X, U], type_params=(X,))
        class SubscriptHolder(Generic[U]):
            res: Pair[str]
        ItemAlias = TypeAliasType("ItemAlias", One[T])
        class Wrapper(Generic[T]):
            res: ItemAlias
        class Root:
            data: dict[str, ItemAlias]
            wrapped: Wrapper[str]
        class ReversedRoot:
            wrapped: Wrapper[str]
            data: dict[str, ItemAlias]
        """,
        Resource=Resource,
        ItemAttributes=ItemAttributes,
    )
    assert str(generate_ts(module.Tree)).strip() == "export type Tree = Array<Tree>;"
    out = TSBuilder().add(module.Tree).add(module.Tree).to_str()
    assert out.count("export type Tree = Array<Tree>;") == 1
    json_out = generate_ts(module.Json).full_str()
    assert (
        "export type Json = Array<Json> | Record<string, Json> | number | string;"
        in json_out
    )
    mutual = TSBuilder().add(module.A).add(module.B).to_str()
    assert mutual.count("export type A = Array<B>;") == 1
    assert mutual.count("export type B = Array<A>;") == 1
    assert str(generate_ts(module.Alias)).strip() == (
        'export type Alias = Resource<ItemAttributes, "item">;'
    )
    assert str(generate_ts(module.GenericAlias)).strip() == (
        "export type GenericAlias<X = unknown> = Resource<ItemAttributes, X>;"
    )
    assert str(generate_ts(module.GenericAlias[str])).strip() == "GenericAlias<string>"
    assert str(generate_ts(module.Strings)).strip() == (
        "export type Strings = Array<string>;"
    )
    enum_out = TSBuilder().add(module.ColorAlias).to_str()
    assert "export type ColorAlias = Color;" in enum_out
    assert enum_out.count("export enum Color {") == 1
    rec_out = generate_ts(module.RecHolder).full_str()
    assert "export type Rec<U = unknown> = Array<Rec<U>> | U;" in rec_out
    assert "x: Rec<U>;" in rec_out
    assert "export interface Rec\n" not in rec_out
    holder_out = generate_ts(module.Holder).full_str()
    assert "res: Captured<U>;" in holder_out
    assert (
        "export type Captured<U = unknown> = Resource<ItemAttributes, U>;" in holder_out
    )
    sub_out = generate_ts(module.SubscriptHolder).full_str()
    assert "res: Pair<string, U>;" in sub_out
    for root in (module.Root, module.ReversedRoot):
        root_out = generate_ts(root).full_str()
        assert "res: ItemAlias<T>;" in root_out
        assert "export type ItemAlias<T extends string = string> = One<T>;" in root_out
