from django.utils import timezone

from .models import Profile


class LastActiveMiddleware:
    """Remember when each logged-in user was last using Artibook (for "Active now" in Messenger).
    Writes to the database at most once every 30 seconds per browser."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = timezone.now().timestamp()
            if now - request.session.get("_last_active_ping", 0) > 30:
                request.session["_last_active_ping"] = now
                Profile.objects.filter(user=user).update(last_active=timezone.now())
        return self.get_response(request)


import re  # noqa: E402

from django.shortcuts import redirect  # noqa: E402

# Admin accounts live in the admin panel, not in the app. They may still *look at* these app pages (to moderate):
ADMIN_CAN_VIEW = [
    r"^/panel/", r"^/admin/", r"^/login/", r"^/logout/", r"^/static/", r"^/media/",
    r"^/manifest\.webmanifest$", r"^/sw\.js$", r"^/offline/$",   # the installable-app files
    r"^/\.well-known/",                                           # Android app link check
    r"^/app/$",                                                   # the Get the app page
    r"^/u/[^/]+/$",                  # someone's profile (read-only for admins)
    r"^/u/[^/]+/github/",            # their GitHub section
    r"^/projects/\d+/$",             # a project page
    r"^/live/\d+/$", r"^/live/\d+/api/poll/$",   # watch a live stream
    r"^/settings/theme/$",           # theme switch inside the panel
]
ADMIN_CAN_VIEW = [re.compile(p) for p in ADMIN_CAN_VIEW]


class AdminSpaceMiddleware:
    """Keep administrator accounts out of the app's user features (feed, posting, chats, friends...)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.is_staff:
            path = request.path
            if path == f"/u/{user.username}/":
                return redirect("panel_me")                 # an admin's "profile" is their admin profile
            if not any(p.match(path) for p in ADMIN_CAN_VIEW):
                return redirect("panel")
        return self.get_response(request)
