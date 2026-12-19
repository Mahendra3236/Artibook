"""Artibook admin panel (staff only): dashboard, live activity log, user management and moderation."""
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.views import redirect_to_login
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST

from .live import live_now
from .models import (ActivityLog, Block, Comment, Conversation, Friendship, Meeting, Message, Post, Project,
                     app_users, friend_ids, last_superuser, log_activity)

KIND_ICON = {
    "signup": "people", "login": "key", "logout": "logout", "post": "pen", "post_delete": "block", "comment": "comment",
    "project": "projects", "project_edit": "projects", "project_delete": "block", "step_done": "spark",
    "friend_request": "users", "friend_accept": "users", "message": "chat", "message_edit": "chat",
    "message_unsend": "chat", "live": "live", "meeting": "video", "block": "block", "settings": "settings",
    "account_delete": "block", "admin": "shield",
}
KIND_TONE = {"signup": "good", "account_delete": "bad", "post_delete": "bad", "project_delete": "bad", "block": "warn",
             "admin": "admin", "live": "live", "meeting": "live", "step_done": "good", "friend_accept": "good"}


def staff_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.is_staff:
            return render(request, "panel/denied.html", status=403)
        return view(request, *args, **kwargs)
    return wrapper


def decorate(entries):
    for a in entries:
        if a.link.startswith("/feed/") or a.link.startswith("/u/"):
            a.link = f"/panel/users/{a.actor_id}/" if a.actor_id else ""
        a.icon = KIND_ICON.get(a.kind, "spark")
        a.tone = KIND_TONE.get(a.kind, "")
    return entries


def daily(qs, field, days=14):
    """Counts per day for the last `days` days (oldest first), including empty days."""
    start = (timezone.localdate() - timedelta(days=days - 1))
    counts = dict(qs.filter(**{f"{field}__date__gte": start}).annotate(d=TruncDate(field)).values("d")
                  .annotate(n=Count("id")).values_list("d", "n"))
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        out.append({"date": d, "n": counts.get(d, 0)})
    top = max([x["n"] for x in out] + [1])
    for x in out:
        x["pct"] = round(100 * x["n"] / top)
    return out


# ---------------- pages ----------------

@staff_required
def dashboard(request):
    now = timezone.now()
    week = now - timedelta(days=7)
    online_cut = now - timedelta(minutes=5)
    stats = [
        {"label": "Builders", "value": app_users().count(), "delta": app_users().filter(date_joined__gte=week).count(),
         "icon": "people", "href": "panel_users"},
        {"label": "Online now", "value": app_users().filter(profile__last_active__gte=online_cut).count(), "icon": "spark",
         "href": "panel_users", "note": "active in the last 5 min"},
        {"label": "Posts", "value": Post.objects.count(), "delta": Post.objects.filter(created__gte=week).count(), "icon": "pen"},
        {"label": "Projects", "value": Project.objects.count(), "delta": Project.objects.filter(created__gte=week).count(), "icon": "projects"},
        {"label": "Messages", "value": Message.objects.exclude(kind="system").count(),
         "delta": Message.objects.exclude(kind="system").filter(created__gte=week).count(), "icon": "chat"},
        {"label": "Live now", "value": live_now().count(), "icon": "live", "note": f"{Meeting.objects.filter(ended__isnull=True, created__gte=now - timedelta(hours=6)).count()} open meetings"},
    ]
    charts = [
        {"title": "New builders", "rows": daily(app_users(), "date_joined")},
        {"title": "Posts", "rows": daily(Post.objects.all(), "created")},
        {"title": "Messages", "rows": daily(Message.objects.exclude(kind="system"), "created")},
    ]
    for c in charts:
        c["total"] = sum(r["n"] for r in c["rows"])
    return render(request, "panel/dashboard.html", {
        "stats": stats, "charts": charts, "section": "dashboard",
        "activity": decorate(list(ActivityLog.objects.select_related("actor")[:12])),
        "newest": app_users().select_related("profile").order_by("-date_joined")[:6],
        "top": app_users().annotate(n=Count("posts", distinct=True), p=Count("projects", distinct=True))
                .filter(Q(n__gt=0) | Q(p__gt=0)).order_by("-n", "-p")[:5],
        "last_id": ActivityLog.objects.values_list("id", flat=True).first() or 0,
    })


@staff_required
def activity(request):
    qs = ActivityLog.objects.select_related("actor")
    kind, q = request.GET.get("kind", ""), request.GET.get("q", "").strip()
    if kind in ActivityLog.Kind.values:
        qs = qs.filter(kind=kind)
    if q:
        qs = qs.filter(Q(actor_name__icontains=q) | Q(summary__icontains=q))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "panel/activity.html", {
        "page": page, "entries": decorate(list(page.object_list)), "kinds": ActivityLog.Kind.choices,
        "kind": kind, "q": q, "section": "activity",
        "last_id": ActivityLog.objects.values_list("id", flat=True).first() or 0,
        "live": not kind and not q and page.number == 1,
    })


@staff_required
def activity_feed(request):
    """New log entries since `after`, for the live-updating lists."""
    after = int(request.GET.get("after") or 0)
    entries = decorate(list(ActivityLog.objects.filter(id__gt=after).select_related("actor")[:30]))
    html = "".join(render_to_string("panel/_entry.html", {"a": e}, request=request) for e in entries)
    return JsonResponse({"html": html, "last": entries[0].id if entries else after, "count": len(entries)})


@staff_required
def users(request):
    q, sort = request.GET.get("q", "").strip(), request.GET.get("sort", "new")
    qs = app_users().select_related("profile").annotate(
        n_posts=Count("posts", distinct=True), n_projects=Count("projects", distinct=True))
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q))
    order = {"new": "-date_joined", "old": "date_joined", "active": "-profile__last_active", "posts": "-n_posts",
             "name": "username"}.get(sort, "-date_joined")
    page = Paginator(qs.order_by(order), 30).get_page(request.GET.get("page"))
    online_cut = timezone.now() - timedelta(minutes=5)
    for u in page.object_list:
        u.online = bool(u.profile.last_active and u.profile.last_active >= online_cut)
    return render(request, "panel/users.html", {"page": page, "q": q, "sort": sort, "section": "users",
                                                "total": app_users().count()})


@staff_required
def user_detail(request, pk):
    person = get_object_or_404(User.objects.select_related("profile"), pk=pk)
    counts = {
        "Posts": person.posts.count(), "Projects": person.projects.count(),
        "Comments": Comment.objects.filter(author=person).count(),
        "Messages sent": Message.objects.filter(sender=person).exclude(kind="system").count(),
        "Friends": len(friend_ids(person)), "Chats": Conversation.objects.filter(memberships__user=person).count(),
        "Blocked by": Block.objects.filter(blocked=person).count(),
    }
    return render(request, "panel/user_detail.html", {
        "person": person, "counts": counts, "section": "users",
        "activity": decorate(list(ActivityLog.objects.filter(actor=person)[:25])),
        "posts": person.posts.select_related("project")[:12], "projects": person.projects.all()[:12],
        "online": bool(person.profile.last_active and person.profile.last_active >= timezone.now() - timedelta(minutes=5)),
    })


# ---------------- actions ----------------

def _guard(request, person):
    """Who an admin may change: never yourself, and only a superuser may touch another superuser or admin."""
    if person == request.user:
        return "You can't do that to your own account."
    if last_superuser(person):
        return "That's the last superuser, so it can't be removed or deactivated."
    if (person.is_superuser or person.is_staff) and not request.user.is_superuser:
        return "Only a superuser can change another admin."
    return None


@staff_required
@require_POST
def delete_user(request, pk):
    person = get_object_or_404(User, pk=pk)
    problem = _guard(request, person)
    if problem:
        messages.error(request, problem)
        return redirect("panel_user", pk)
    if request.POST.get("confirm_username") != person.username:
        messages.error(request, "The username you typed doesn't match. Nothing was deleted.")
        return redirect("panel_user", pk)
    if not request.user.check_password(request.POST.get("password", "")):
        messages.error(request, "Your admin password isn't right. Nothing was deleted.")
        return redirect("panel_user", pk)
    name = person.username
    reason = request.POST.get("reason", "").strip()[:120]
    log_activity("admin", request.user, f"{request.user.username} permanently removed user “{name}”" + (f" ({reason})" if reason else ""))
    person.delete()      # also removes their posts, photos/videos, projects, comments, messages and chats memberships
    messages.success(request, f"“{name}” and everything they created have been permanently removed.")
    return redirect("panel_users")


@staff_required
@require_POST
def toggle_active(request, pk):
    person = get_object_or_404(User, pk=pk)
    problem = _guard(request, person)
    if problem:
        messages.error(request, problem)
    else:
        person.is_active = not person.is_active
        person.save(update_fields=["is_active"])
        verb = "reactivated" if person.is_active else "deactivated"
        log_activity("admin", request.user, f"{request.user.username} {verb} {person.username}'s account")
        messages.success(request, f"{person.username}'s account was {verb}.")
    return redirect("panel_user", pk)


@staff_required
@require_POST
def toggle_staff(request, pk):
    person = get_object_or_404(User, pk=pk)
    if not request.user.is_superuser:
        messages.error(request, "Only a superuser can give or remove admin rights.")
    elif person == request.user:
        messages.error(request, "You can't change your own admin rights.")
    else:
        person.is_staff = not person.is_staff
        person.save(update_fields=["is_staff"])
        verb = "made {} an admin" if person.is_staff else "removed admin rights from {}"
        log_activity("admin", request.user, f"{request.user.username} {verb.format(person.username)}")
        messages.success(request, "Admin rights updated.")
    return redirect("panel_user", pk)


@staff_required
@require_POST
def delete_post(request, pk):
    post = get_object_or_404(Post.objects.select_related("author"), pk=pk)
    owner = post.author
    log_activity("admin", request.user, f"{request.user.username} removed a post by {owner.username}")
    post.delete()
    messages.success(request, f"Post by {owner.username} removed.")
    return redirect("panel_user", owner.pk)


# ---------------- the admin's own profile & the administrators list ----------------

from django import forms  # noqa: E402
from django.contrib.auth import update_session_auth_hash  # noqa: E402
from django.contrib.auth.forms import PasswordChangeForm  # noqa: E402


class AdminProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]


class NewAdminForm(forms.Form):
    username = forms.CharField(max_length=150)
    email = forms.EmailField(required=False)
    password = forms.CharField(widget=forms.PasswordInput, min_length=8)
    superuser = forms.BooleanField(required=False, label="Superuser (can manage other admins)")

    def clean_username(self):
        name = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("That username is taken.")
        return name


@staff_required
def me(request):
    form = AdminProfileForm(request.POST if request.POST.get("form") == "profile" else None, instance=request.user)
    pw = PasswordChangeForm(request.user, request.POST if request.POST.get("form") == "password" else None)
    if request.method == "POST":
        if request.POST.get("form") == "profile" and form.is_valid():
            form.save()
            messages.success(request, "Admin profile saved.")
            return redirect("panel_me")
        if request.POST.get("form") == "password" and pw.is_valid():
            pw.save()
            update_session_auth_hash(request, pw.user)
            log_activity("admin", request.user, f"{request.user.username} changed their admin password")
            messages.success(request, "Password changed.")
            return redirect("panel_me")
    mine = ActivityLog.objects.filter(actor=request.user)
    return render(request, "panel/me.html", {
        "form": form, "pw": pw, "section": "me",
        "actions": decorate(list(mine.filter(kind="admin")[:20])),
        "n_actions": mine.filter(kind="admin").count(), "n_logins": mine.filter(kind="login").count(),
    })


@staff_required
def admins(request):
    form = NewAdminForm(request.POST or None) if request.user.is_superuser else None
    if request.method == "POST" and form is not None and form.is_valid():
        d = form.cleaned_data
        u = User.objects.create_user(d["username"], d["email"], d["password"], is_staff=True, is_superuser=d["superuser"])
        log_activity("admin", request.user, f"{request.user.username} added administrator “{u.username}”"
                     + (" (superuser)" if u.is_superuser else ""))
        messages.success(request, f"Administrator “{u.username}” created. They can log in now.")
        return redirect("panel_admins")
    return render(request, "panel/admins.html", {
        "admins": User.objects.filter(is_staff=True).select_related("profile").order_by("-is_superuser", "username"),
        "form": form, "section": "admins",
    })
