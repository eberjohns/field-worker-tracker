"""Pydantic field types for country codes (the list itself is ``fw.rules.countries``)."""

from typing import Annotated

from pydantic import AfterValidator, Field

from fw.rules.countries import COUNTRY_CODES, validate_country_code

_DESCRIPTION = f"Country code, one of: {', '.join(COUNTRY_CODES)} (fw.rules.countries)."

CountryCode = Annotated[str, AfterValidator(validate_country_code), Field(description=_DESCRIPTION)]
"""A known country code, upper-cased; anything else is a 422 naming the allowed codes."""

COUNTRY_PATTERN = f"^({'|'.join(COUNTRY_CODES)})$"
"""For query parameters."""
