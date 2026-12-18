"""Regression tests for named type aliases of generic types (issue #11)."""

import sys
import typing
from typing import Generic, Literal, TypeVar

import pytest

from py2ts import generate_ts
from py2ts.builder import TSBuilder

A = TypeVar("A")
T = TypeVar("T", bound=str)


class ItemAttributes:
    title: str | None


class Resource(Generic[A, T]):
    type: T
    id: str
    attributes: A


ItemResource = Resource[ItemAttributes, Literal["item"]]


@pytest.mark.xfail(strict=True, reason="issue #11: plain generic aliases are inlined")
def test_plain_alias_keeps_name():
    expected = 'export type ItemResource = Resource<ItemAttributes, "item">;'

    assert str(generate_ts(ItemResource)).strip() == expected
    assert expected in TSBuilder().add(ItemResource).to_str()


@pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 requires Python 3.12+")
@pytest.mark.xfail(
    strict=True, reason="issue #11: PEP 695 aliases raise NotImplementedError"
)
def test_pep695_alias_keeps_name():
    # Same as `type ItemAlias = Resource[ItemAttributes, Literal["item"]]` in
    # Python 3.12+; the constructor keeps this file parseable on 3.11.
    alias = typing.TypeAliasType("ItemAlias", Resource[ItemAttributes, Literal["item"]])
    expected = 'export type ItemAlias = Resource<ItemAttributes, "item">;'

    assert str(generate_ts(alias)).strip() == expected
    assert expected in TSBuilder().add(alias).to_str()
