from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Self, TypedDict

EmptyInterfaceMode = Literal["interface", "alias", "object"]


class MinimalConfig(TypedDict, total=False):
    """Configuration for the py2ts module."""

    # The maximum length of a comment line.
    comment_line_length: int

    # Whether to treat None as null in TypeScript. Otherwise, None will be treated as
    # undefined.
    none_as_null: bool

    # Add "export" keyword to generated interfaces and enums
    export_interfaces: bool

    # Any as unknown
    any_as_unknown: bool

    # How to render empty interfaces: keep them, alias them to object, or use object
    empty_interface_mode: EmptyInterfaceMode

    indent_with_tabs: bool
    indent_size: int


@dataclass
class Config:
    """Configuration for the py2ts module."""

    # The maximum length of a comment line.
    comment_line_length: int = 80

    # Whether to treat None as null in TypeScript. Otherwise, None will be treated as
    # undefined.
    none_as_null: bool = True

    # Add "export" keyword to generated interfaces and enums
    export_interfaces: bool = True

    # Any as unknown
    any_as_unknown: bool = True

    # How to render empty interfaces: keep them, alias them to object, or use object
    empty_interface_mode: EmptyInterfaceMode = "alias"

    # Tabs vs Space
    indent_with_tabs: bool = True
    # Only used if indent_with_tabs is False
    indent_size: int = 4

    def override(self, config: MinimalConfig) -> Self:
        """Override the configuration in place with the provided configuration."""
        self.comment_line_length = config.get(
            "comment_line_length", self.comment_line_length
        )
        self.none_as_null = config.get("none_as_null", self.none_as_null)
        self.export_interfaces = config.get("export_interfaces", self.export_interfaces)
        self.indent_with_tabs = config.get("indent_with_tabs", self.indent_with_tabs)
        self.indent_size = config.get("indent_size", self.indent_size)
        self.any_as_unknown = config.get("any_as_unknown", self.any_as_unknown)
        self.empty_interface_mode = config.get(
            "empty_interface_mode", self.empty_interface_mode
        )
        return self

    @property
    def tab(self) -> str:
        """Return the indentation string based on the configuration."""
        return "\t" if self.indent_with_tabs else " " * self.indent_size

    def reset(self) -> None:
        """Reset the configuration to the default values."""
        self.__dict__.update(Config().__dict__)


CONFIG = Config()
