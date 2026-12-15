from dataclasses import dataclass
from datetime import date

from hms.domain.errors import InvalidInput

MAX_MINOR = 99_999_999_999


@dataclass(frozen=True, slots=True)
class Money:
    minor: int

    def __post_init__(self) -> None:
        if type(self.minor) is not int or not 1 <= self.minor <= MAX_MINOR:
            raise InvalidInput("amount_out_of_range")


@dataclass(frozen=True, slots=True, order=True)
class Period:
    year: int
    month: int

    def __post_init__(self) -> None:
        try:
            date(self.year, self.month, 1)
        except (TypeError, ValueError) as error:
            raise InvalidInput("invalid_period") from error


def name_key(value: str) -> str:
    return " ".join(value.split()).casefold()
