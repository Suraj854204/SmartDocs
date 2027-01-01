"""Money as integer minor units. No floats anywhere.

Parsing is deliberately strict: an amount we are not sure how to read returns None,
and the rules turn that into "needs human review". Guessing would be worse.
"""
import re

# currency -> number of decimal places. Anything not listed needs a human.
CURRENCIES = {"INR": 2, "GBP": 2, "USD": 2, "EUR": 2, "AUD": 2, "CAD": 2, "SGD": 2, "AED": 2, "JPY": 0}

_PLAIN = r"\d+"
_WESTERN = r"\d{1,3}(?:,\d{3})+"          # 1,234,567
_INDIAN = r"\d{1,2}(?:,\d{2})*,\d{3}"     # 12,34,567
_AMOUNT = re.compile(rf"^(-)?({_WESTERN}|{_INDIAN}|{_PLAIN})(?:\.(\d+))?$")


def to_minor(text, currency):
    """'1,23,456.50' INR -> 12345650. None if missing, ambiguous or too precise."""
    if text is None or currency not in CURRENCIES:
        return None
    match = _AMOUNT.match(str(text).strip())
    if not match:
        return None
    sign, whole, fraction = match.groups()
    places = CURRENCIES[currency]
    fraction = fraction or ""
    if fraction[places:].strip("0"):
        return None  # more precision than the currency has
    fraction = fraction[:places].ljust(places, "0")
    value = int(whole.replace(",", "") + fraction)
    return -value if sign else value


def show(minor, currency):
    if minor is None:
        return "?"
    places = CURRENCIES.get(currency, 2)
    sign = "-" if minor < 0 else ""
    whole, fraction = divmod(abs(minor), 10 ** places)
    tail = f".{fraction:0{places}d}" if places else ""
    return f"{sign}{currency} {whole:,}{tail}"
