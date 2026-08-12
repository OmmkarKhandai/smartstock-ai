"""The one definition of what a stock quantity is.

Stock used to be an integer everywhere, which said "you can only ever
have a whole number of things". That is true of cans in a vending
machine and false of rice in a kirana shop, where 1.5 kg is an ordinary
sale. Quantities are now `Numeric(12, 3)` in Postgres and `Decimal` in
Python.

**Decimal, never float, for the arithmetic.** Binary floating point
cannot represent 0.1 exactly, so 0.1 + 0.2 is 0.30000000000000004 and a
few hundred sales of loose goods drift a stock level away from the sum
of its own transactions — breaking the M4 invariant in a way no test
with round numbers would ever catch.

**JSON numbers, not JSON strings, on the wire.** Pydantic's default is
to serialise Decimal as a string, to protect precision. That protection
is imaginary here: JavaScript has no decimal type, so the browser turns
it into a double the moment it parses it either way. What the string
default *would* do is silently break arithmetic in the clients — JS
`0 + "19.5"` is `"019.5"`, not `19.5`.

Emitting a number is safe at this precision and only at this precision:
`Numeric(12, 3)` tops out at 999999999.999, which is 10^12 when scaled
to whole thousandths, comfortably inside the 2^53 (~9.007 * 10^15)
range a double represents exactly. Every value we can store therefore
survives the round trip intact. Widen MAX_DIGITS beyond ~15 and that
stops being true, so widen the serialisation story at the same time.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import Field, PlainSerializer
from sqlalchemy import Numeric

MAX_DIGITS = 12
DECIMAL_PLACES = 3

# The column type, defined here beside the precision it depends on.
# It lived in features/inventory/models.py, which meant two other
# feature modules imported a shared database type out of one feature's
# models — and the scale could drift from the constants above without
# anything noticing.
QUANTITY = Numeric(MAX_DIGITS, DECIMAL_PLACES)

# Rejecting excess precision at the edge rather than letting Postgres
# round it: a caller who sends 0.0005 kg should be told the system does
# not keep tenths of a gram, not have it quietly become 0.001.
Quantity = Annotated[
    Decimal,
    Field(max_digits=MAX_DIGITS, decimal_places=DECIMAL_PLACES),
    PlainSerializer(float, return_type=float, when_used="json"),
]

ZERO = Decimal(0)


def format_quantity(value: Decimal) -> str:
    """Render a quantity the way a person would write it.

    Postgres hands back the column's full scale, so 19 comes out as
    Decimal('19.000') and an error message would read "19.000 available"
    to someone counting cans. normalize() drops the dead zeros.

    The "f" format is not decoration: normalize() turns Decimal('100.000')
    into Decimal('1E+2'), and str() of that is "1E+2". Formatting with
    "f" forces plain notation, so 100 stays 100.
    """
    return format(value.normalize(), "f")
