from typing import Generic, TypeVar

import pytest
from pydantic import BaseModel

from py2ts import generate_ts
from py2ts.builder import TSBuilder
from py2ts.config import CONFIG


@pytest.fixture(autouse=True)
def reset_config():
    CONFIG.reset()
    yield
    CONFIG.reset()


def test_empty_interfaces_are_aliased_by_default():
    class Empty:
        pass

    class Holder:
        empty: Empty

    class Derived(Empty):
        value: str

    out = TSBuilder().add(Holder).add(Derived).to_str()

    assert "export type Empty = object;" in out
    assert "empty: Empty;" in out
    assert "extends Empty" not in out
    assert str(generate_ts(Empty)) == "export type Empty = object;\n"


def test_empty_interfaces_can_be_kept():
    class Empty:
        pass

    class Holder:
        empty: Empty

    CONFIG.empty_interface_mode = "interface"
    out = TSBuilder().add(Holder).to_str()

    assert "export interface Empty {\n}" in out
    assert "empty: Empty;" in out


def test_empty_interfaces_can_be_dropped():
    class Empty:
        pass

    class Holder:
        empty: Empty
        maybe: Empty | None
        items: list[Empty]
        data: dict[str, Empty]

    CONFIG.empty_interface_mode = "object"
    out = TSBuilder().add(Holder).to_str()

    assert "Empty" not in out
    assert "empty: object;" in out
    assert "maybe: null | object;" in out
    assert "items: Array<object>;" in out
    assert "data: Record<string, object>;" in out
    assert str(generate_ts(Empty)) == "object"
    assert TSBuilder().add(Empty).to_str() == ""


def test_empty_interface_generic_bound_renders_as_object():
    class Base(BaseModel):
        pass

    attr = TypeVar("attr", bound=Base)

    class Resource(BaseModel, Generic[attr]):
        attributes: attr

    out = generate_ts(Resource, config={"empty_interface_mode": "object"}).full_str()

    assert "Base" not in out
    assert "Resource<attr extends object = object>" in out
