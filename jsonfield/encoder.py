"""
Compatibility shim for jsonfield2 encoder.

Provides a JSONEncoder class for compatibility with old migrations
that reference jsonfield.encoder.JSONEncoder.
"""

import json


class JSONEncoder(json.JSONEncoder):
    """
    Compatibility wrapper for jsonfield2's JSONEncoder.

    Django's native JSONField handles encoding internally,
    so this is just a passthrough to the standard json.JSONEncoder.
    """

    pass
