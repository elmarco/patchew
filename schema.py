#!/usr/bin/env python3
#
# Copyright 2016 Red Hat, Inc.
#
# Authors:
#     Fam Zheng <famz@redhat.com>
#
# This work is licensed under the MIT License.  Please see the LICENSE file or
# http://opensource.org/licenses/MIT.

"""Data schema classes"""

from __future__ import annotations

from typing import Any, Callable, Optional, Union


class Schema:
    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
    ) -> None:
        self.name = name
        self.title = title or name
        self.desc = desc
        self.required = required


class StringSchema(Schema):
    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
        default: str = "",
        multiline: bool = False,
    ) -> None:
        super().__init__(name, title, desc, required)
        self.multiline = multiline
        self.default = default


class IntegerSchema(Schema):
    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
        default: int = 0,
    ) -> None:
        super().__init__(name, title, desc, required)
        self.default = default


class EnumSchema(Schema):
    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
        enums: Union[
            dict[str, dict[str, str]], Callable[[], Any], list[str]
        ] = lambda: [],
    ) -> None:
        super().__init__(name, title, desc, required)
        self.enums = enums


class BooleanSchema(Schema):
    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
        default: Union[bool, int] = 0,
    ) -> None:
        super().__init__(name, title, desc, required)
        self.default = default


class MapSchema(Schema):
    """Homogeneous map from string to items"""

    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
        item: Optional[Schema] = None,
    ) -> None:
        super().__init__(name, title, desc, required)
        self.item = item


class ArraySchema(Schema):
    """A fixed array of items"""

    def __init__(
        self,
        name: str,
        title: Optional[str] = None,
        desc: Optional[str] = None,
        required: bool = False,
        members: Optional[list[Schema]] = None,
    ) -> None:
        super().__init__(name, title, desc, required)
        self.members = members if members is not None else []
