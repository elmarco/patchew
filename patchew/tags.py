#!/usr/bin/env python3
#
# Copyright 2018 Red Hat, Inc.
#
# Authors:
#     Paolo Bonzini <pbonzini@redhat.com>
#
# This work is licensed under the MIT License.  Please see the LICENSE file or
# http://opensource.org/licenses/MIT.

from __future__ import annotations

from collections import deque
import io
import operator
import re
from typing import Any, Iterator, Optional, Union

from django import template
from patchew import logviewer

# The basic implementation uses generators.  The filters simply apply join
# to the result of the generators.


def lines_iter(value: Union[str, io.IOBase]) -> Iterator[str]:
    if not isinstance(value, io.IOBase):
        # StringIO provides a generator to split lines.
        value = io.StringIO(value)
    # "chomp" the newlines on each line.  Using operator and map does
    # everything in the interpreter, avoiding the overhead of a generator.
    return map(operator.methodcaller("rstrip", "\r\n"), value)


# To understand grep_iter, it may help to first study this implementation
# of a "tail" iterator, which is based on the same circular array idea:
#
#    def tail_lines_iter(value, n):
#        lines = [None] * n
#        lineno = 0
#        for line in lines_iter(value):
#            lines[lineno % n] = line
#            lineno += 1
#
#        for i in range(max(lineno - n, 0), lineno):
#            yield lines[i % n]
#
# Basic "grep" prints one line when the match is on the last line, so
# "grep" is a variation on tail_lines with n=1; likewise, "grep -B1" is
# a variantion on tail_lines with n=2, etc.


def grep_iter(
    value: Union[str, io.IOBase],
    regex: str,
    n_before: int,
    n_after: int,
    sep: Optional[str],
) -> Iterator[str]:
    n = n_before + 1
    lines: list[Optional[str]] = [None] * n
    stop = lineno = 0
    for line in lines_iter(value):
        # Print the (lineno - n)-th line.  Each element of lines[] is used
        # just before it is thrown away.
        if lineno - n >= 0 and lineno - n < stop:
            yield lines[lineno % n]  # type: ignore[misc]
        if re.search(regex, line):
            if lineno - n >= stop and sep is not None and stop > 0:
                yield sep
            stop = lineno + n_after + 1
        lines[lineno % n] = line
        lineno += 1

    for i in range(max(lineno - n, 0), min(stop, lineno)):
        yield lines[i % n]  # type: ignore[misc]


# Similar to sed "/abc/,/def/p" except that the last line can
# be excluded.
def lines_between_iter(
    value: Union[str, io.IOBase],
    start: str,
    stop: str,
    include_last: bool = True,
) -> Iterator[str]:
    inside = False
    for line in lines_iter(value):
        if inside and re.search(stop, line):
            inside = False
            if include_last:
                yield line
                continue
            # If include_last is false, immediately look
            # for the next range.

        if not inside and re.search(start, line):
            inside = True

        if inside:
            yield line


register = template.Library()


@register.simple_tag
@register.filter
def ansi2text(value: str) -> str:
    return "".join(logviewer.ansi2text(value))


@register.simple_tag
@register.filter
def tail_lines(value: Union[str, io.IOBase], n: int) -> str:
    lines = deque(lines_iter(value), n)
    return "\n".join(lines)


@register.simple_tag
@register.filter
def grep(value: Union[str, io.IOBase], regex: str, sep: Optional[str] = None) -> str:
    return "\n".join(grep_iter(value, regex, 0, 0, sep))


@register.simple_tag
@register.filter
def grep_A(
    value: Union[str, io.IOBase], regex: str, n: int = 3, sep: str = "---"
) -> str:
    return "\n".join(grep_iter(value, regex, 0, n, sep))


@register.simple_tag
@register.filter
def grep_B(
    value: Union[str, io.IOBase], regex: str, n: int = 3, sep: str = "---"
) -> str:
    return "\n".join(grep_iter(value, regex, n, 0, sep))


@register.simple_tag
@register.filter
def grep_C(
    value: Union[str, io.IOBase], regex: str, n: int = 3, sep: str = "---"
) -> str:
    return "\n".join(grep_iter(value, regex, n, n, sep))


@register.simple_tag
def lines_between(
    value: Union[str, io.IOBase], start: str, stop: str, include_last: bool = True
) -> str:
    return "\n".join(lines_between_iter(value, start, stop, include_last))


@register.filter
def modulo(num: int, val: int) -> int:
    return num % val


@register.filter
def get(dictionary: dict[Any, Any], key: Any) -> Any:
    return dictionary[key]
