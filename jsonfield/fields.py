"""
Compatibility shim for jsonfield2 fields.

Maps the old jsonfield2 field classes to Django's native JSONField.
"""

from django.db.models import JSONField as DjangoJSONField


class JSONField(DjangoJSONField):
    """
    Compatibility wrapper for jsonfield2's JSONField.

    Accepts and ignores the old dump_kwargs/load_kwargs parameters
    that were used by jsonfield2.
    """

    def __init__(self, *args, dump_kwargs=None, load_kwargs=None, **kwargs):
        # Ignore jsonfield2-specific kwargs, pass rest to Django's JSONField
        super().__init__(*args, **kwargs)


class JSONCharField(DjangoJSONField):
    """
    Compatibility wrapper for jsonfield2's JSONCharField.

    JSONCharField stored JSON in a CharField. Django's native JSONField
    uses the database's native JSON type which is more efficient.
    The max_length parameter is accepted but ignored since native JSON
    fields don't have length limits.
    """

    def __init__(
        self, *args, max_length=None, dump_kwargs=None, load_kwargs=None, **kwargs
    ):
        # Ignore max_length and jsonfield2-specific kwargs
        super().__init__(*args, **kwargs)
