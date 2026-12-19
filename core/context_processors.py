from datetime import datetime

from .models import Comment, Friendship, settings_for
from .live import live_now
from .messenger import unread_total


def notification_badge(request):
    """Number shown on the notification lightbulb in the top bar."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    prefs = settings_for(user)
    count = 0
    if prefs.notify_friend_requests:
        count += Friendship.objects.filter(to_user=user, status=Friendship.Status.PENDING).count()
    if prefs.notify_comments:
        comments = Comment.objects.filter(post__author=user).exclude(author=user)
        seen = request.session.get("notif_seen")
        if seen:
            comments = comments.filter(created__gt=datetime.fromisoformat(seen))
        count += comments.count()
    return {"notif_count": count, "live_count": live_now().exclude(host=user).count(),
            "msg_count": unread_total(user) if prefs.notify_messages else 0, "prefs": prefs}
