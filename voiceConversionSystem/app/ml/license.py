from collections.abc import Iterator
from contextlib import contextmanager
import os

from app.core.errors import ModelUnavailableError


@contextmanager
def coqui_noncommercial_license(accepted: bool) -> Iterator[None]:
    """Pass explicit app-level CPML acceptance to Coqui's noninteractive loader."""
    if not accepted:
        raise ModelUnavailableError(
            "XTTS-v2 requires explicit acceptance of its non-commercial model license."
        )
    previous = os.environ.get("COQUI_TOS_AGREED")
    os.environ["COQUI_TOS_AGREED"] = "1"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("COQUI_TOS_AGREED", None)
        else:
            os.environ["COQUI_TOS_AGREED"] = previous
