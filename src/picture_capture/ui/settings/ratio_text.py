"""Exact decimal presentation of a stored float ratio in percent controls."""
from decimal import Decimal, localcontext


def ratio_to_percent_text(value):
    # Use the float's shortest round-trip decimal, not binary * 100.
    # The expanded context also supports very small legacy finite ratios.
    with localcontext() as context:
        context.prec = 32
        percent = Decimal(str(float(value))) * 100
        text = format(percent, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def percent_text_to_ratio(value):
    with localcontext() as context:
        context.prec = 32
        return float(Decimal(str(value).strip()) / 100)
