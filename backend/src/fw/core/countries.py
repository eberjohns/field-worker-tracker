"""Pydantic field types for country codes (the list itself is ``fw.rules.countries``)."""

from typing import Annotated

from pydantic import AfterValidator, Field

from fw.rules.countries import validate_country_code

_DESCRIPTION = "Country code: an active country in Settings › Countries (fw.rules.countries)."

CountryCode = Annotated[str, AfterValidator(validate_country_code), Field(description=_DESCRIPTION)]
"""A known, active country code, upper-cased; anything else is a 422 naming the allowed codes."""

OptionalCountryQuery = Annotated[
    str | None, AfterValidator(lambda v: None if v is None else validate_country_code(v))
]
"""For query parameters: an active country code, or nothing."""
