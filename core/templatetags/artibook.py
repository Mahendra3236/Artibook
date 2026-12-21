from django import template

from ..models import CATEGORY_EMOJI

register = template.Library()


@register.filter
def cat_emoji(value):
    """{{ post.category|cat_emoji }} -> 💡"""
    return CATEGORY_EMOJI.get(value, "✦")


@register.filter
def ago(value):
    """Short time label for chat lists: now, 5m, 3h, 2d, or a date."""
    from django.utils import timezone
    if not value:
        return ""
    secs = (timezone.now() - value).total_seconds()
    if secs < 60:
        return "now"
    if secs < 3600:
        return f"{int(secs // 60)}m"
    if secs < 86400:
        return f"{int(secs // 3600)}h"
    if secs < 7 * 86400:
        return f"{int(secs // 86400)}d"
    return value.strftime("%b %d").replace(" 0", " ")


@register.filter
def epoch_ms(value):
    """Exact time in milliseconds, used by the chat to compare with delivered/seen times."""
    return int(value.timestamp() * 1000) if value else 0


@register.simple_tag
def vstatic(path):
    """Like {% static %}, but adds ?v=<last change time> so browsers always load the newest version."""
    import os
    from django.contrib.staticfiles import finders
    from django.templatetags.static import static
    found = finders.find(path)
    version = int(os.path.getmtime(found)) if found else 0
    return f"{static(path)}?v={version}"


@register.filter
def avatar_bg(user):
    """Attributes that turn a letter-avatar into the person's photo (when they have one)."""
    from django.utils.html import format_html
    try:
        photo = user.profile.photo
    except Exception:
        return ""
    if not photo:
        return ""
    return format_html(' data-photo style="background-image:url(\'{}\')"', photo.url)
