"""Keep the historical CKEditor 4 migration importable without its runtime."""

from django.db import models


class RichTextField(models.TextField):
    """CKEditor 4 stored ordinary text in the existing description column."""
