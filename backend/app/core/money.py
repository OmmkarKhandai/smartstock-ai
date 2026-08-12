"""The one definition of what a money amount is.

Deliberately a sibling of `quantity.py` rather than a reuse of it. The
two look alike and are not the same thing: a quantity is three decimal
places because rice is weighed in grams, money is two because a paisa is
the smallest thing anyone can pay. Folding them into one type would mean
one of the two silently getting the wrong scale, and prices are exactly
where that would be least noticeable and most expensive.

**Decimal, never float.** The same reason as quantities, only worse:
0.1 + 0.2 is 0.30000000000000004, and a day's takings is a few hundred
additions. Money that does not add up is the fastest way to lose a
shopkeeper's trust in everything else the app says.

**JSON numbers, not strings**, matching quantity.py — and for the same
reason, which is worth restating rather than assumed. Pydantic defaults
to a string to protect precision, but JavaScript has no decimal type, so
the browser makes it a double either way; what the string default really
does is break arithmetic in the clients (`0 + "58.5"` is `"058.5"`). It
is safe only because of the declared precision: NUMERIC(12, 2) tops out
at 9999999999.99, which is 10^12 in whole paise, comfortably inside the
2^53 a double holds exactly. Widen MAX_DIGITS and this argument has to
be made again.

**One currency per tenant, and no conversion anywhere.** `tenants.currency`
says how to *print* an amount. Nothing here converts between currencies,
and nothing should without a rates source and a decision about which
day's rate a historical sale is worth — which is a different milestone.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import Field, PlainSerializer
from sqlalchemy import Numeric

MAX_DIGITS = 12
DECIMAL_PLACES = 2

# The column type, beside the precision it depends on — same reasoning
# as QUANTITY in quantity.py.
MONEY = Numeric(MAX_DIGITS, DECIMAL_PLACES)

DEFAULT_CURRENCY = "INR"
# ISO 4217: three uppercase letters. Validated rather than free text so a
# tenant cannot end up with "Rs" in one place and "INR" in another.
CURRENCY_PATTERN = r"^[A-Z]{3}$"

# Rejected at the edge rather than rounded by Postgres: a caller sending
# 58.505 should be told the system does not keep half-paise, not have it
# quietly become 58.51 and disagree with their own invoice.
Money = Annotated[
    Decimal,
    Field(max_digits=MAX_DIGITS, decimal_places=DECIMAL_PLACES),
    PlainSerializer(float, return_type=float, when_used="json"),
]

# Prices are never negative. A refund is a transaction with a negative
# *quantity*, not a negative price — keeping the sign in one place is
# what makes the arithmetic reconstructible.
Price = Annotated[Money, Field(ge=0)]
