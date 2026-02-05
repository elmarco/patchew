#!/usr/bin/env python3
#
# Copyright 2016 Red Hat, Inc.
#
# Authors:
#     Fam Zheng <famz@redhat.com>
#
# This work is licensed under the MIT License.  Please see the LICENSE file or
# http://opensource.org/licenses/MIT.

"""
The patchew event framework
"""

from __future__ import annotations

from typing import Any, Callable, Optional

EventHandler = Callable[..., None]

_handlers: dict[Optional[str], list[EventHandler]] = {}

_events: dict[str, dict[str, str]] = {}


def register_handler(event: Optional[str], handler: EventHandler) -> None:
    """Register an event hander. It will be called when the event is emitted.
    If event is None, all events will be dispatched to the handler"""
    _handlers.setdefault(event, [])
    _handlers[event].append(handler)


def declare_event(event: str, **params: str) -> None:
    """Declare an event that the caller will emit later, with kwarg names as
    the event argument names, and values as the descriptions."""
    assert event not in _events
    _events[event] = params


def emit_event(event: str, **params: Any) -> None:
    """Emit an event that was previously declared, and call all the registered
    handlers."""
    assert event in _events
    for keyword in params:
        assert keyword in _events[event]
    for handler in _handlers.get(event, []) + _handlers.get(None, []):
        try:
            handler(event, **params)
        except:
            import traceback

            traceback.print_exc()


def get_events_info() -> dict[str, dict[str, str]]:
    return _events.copy()
