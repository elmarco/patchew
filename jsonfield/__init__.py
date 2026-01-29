"""
Compatibility shim for the removed jsonfield2 package.

This module provides compatibility classes that map the old jsonfield2
API to Django's native JSONField, allowing existing migrations to load
without modification.
"""

from .fields import JSONField, JSONCharField

__all__ = ["JSONField", "JSONCharField"]
