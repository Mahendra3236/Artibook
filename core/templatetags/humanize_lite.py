from django import template

register = template.Library()


@register.filter
def compact(n):
    """1234 -> 1.2k, 2500000 -> 2.5M"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return n
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        return f"{n / 1_000:.1f}k".replace(".0k", "k")
    return str(n)


@register.filter
def upto(value, sep):
    """'2 days, 3 hours' -> '2 days'"""
    return str(value).split(sep)[0]
