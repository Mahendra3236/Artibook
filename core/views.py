from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .live import live_now
from .forms import (CommentForm, PlanStepForm, PostForm, ProfileForm,
                    ProjectForm, SignUpForm)
from .models import (Block, Category, Comment, Friendship, PlanStep, Post, Project, UserSettings, blocked_ids, is_blocked, settings_for,
                     friend_ids, friendship_between)


def back_to(request, *fallback):
    """Redirect to the form's "next" field if it is a safe local URL, else to fallback."""
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return redirect(nxt)
    return redirect(*fallback)


# ---------- public ----------

def landing(request):
    if request.user.is_authenticated:
        return redirect("feed")
    stats = {
        "users": User.objects.filter(is_staff=False).count(),
        "projects": Project.objects.filter(visibility=Project.Visibility.PUBLIC).count(),
        "posts": Post.objects.count(),
    }
    return render(request, "core/landing.html", {"stats": stats})


class ArtibookLoginView(auth_views.LoginView):
    """Normal users go to their feed; administrator accounts go straight to the admin panel."""
    redirect_authenticated_user = True

    def get_success_url(self):
        if self.request.user.is_staff:
            nxt = self.get_redirect_url()
            return nxt if nxt.startswith(("/panel/", "/admin/")) else "/panel/"
        return super().get_success_url()


def signup(request):
    if request.user.is_authenticated:
        return redirect("feed")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Welcome to Artibook! Start by creating your first project.")
        return redirect("project_create")
    return render(request, "registration/signup.html", {"form": form})


def logout_view(request):
    """GET: ask to confirm. POST: log out and show the goodbye page."""
    if request.method == "POST":
        logout(request)
        return render(request, "registration/goodbye.html")
    if not request.user.is_authenticated:
        return redirect("login")
    return render(request, "registration/logout_confirm.html")


# ---------- feed & posts ----------

def visible_projects_for(user):
    """Projects this user may see, newest first (public + friends-only of friends + own)."""
    q = Q(visibility=Project.Visibility.PUBLIC)
    if user.is_authenticated:
        q |= Q(owner=user) | Q(visibility=Project.Visibility.FRIENDS, owner_id__in=friend_ids(user))
    return Project.objects.filter(q).select_related("owner").order_by("-updated")


@login_required
def feed(request):
    posts = (Post.objects.select_related("author", "author__profile", "project")
             .prefetch_related("comments__author")
             .annotate(like_count=Count("likes", distinct=True))
             .order_by("-created"))
    hidden = blocked_ids(request.user)
    posts = posts.exclude(author_id__in=hidden)
    scope = request.GET.get("scope", "all")
    category = request.GET.get("category", "")
    if scope == "friends":
        posts = posts.filter(author_id__in=friend_ids(request.user) | {request.user.id})
    if category in Category.values:
        posts = posts.filter(category=category)

    liked = set(request.user.liked_posts.values_list("id", flat=True))
    posts = list(posts[:50])
    for p in posts:
        p.liked = p.id in liked
        p.show_project = p.project and p.project.can_view(request.user)

    # "Project rings" row at the top: newest visible project of each other builder
    rings, seen = [], set()
    for proj in visible_projects_for(request.user).exclude(owner=request.user).exclude(owner_id__in=hidden)[:60]:
        if proj.owner_id not in seen:
            seen.add(proj.owner_id)
            rings.append(proj)
        if len(rings) == 12:
            break

    live = list(live_now().exclude(host=request.user).exclude(host_id__in=hidden)[:10])
    live_hosts = {s.host_id for s in live}
    rings = [p for p in rings if p.owner_id not in live_hosts]

    suggestions = (User.objects.filter(is_staff=False).exclude(id__in=friend_ids(request.user) | {request.user.id})
                   .exclude(friend_requests_received__from_user=request.user)
                   .exclude(friend_requests_sent__to_user=request.user)
                   .exclude(id__in=hidden).exclude(settings__show_in_suggestions=False)
                   .exclude(settings__who_can_friend="nobody")
                   .order_by("?")[:4])
    return render(request, "core/feed.html", {
        "live": live,
        "posts": posts, "scope": scope, "category": category,
        "categories": Category.choices, "comment_form": CommentForm(),
        "suggestions": suggestions, "rings": rings,
    })


@login_required
def compose(request):
    form = PostForm(request.POST or None, request.FILES or None, user=request.user,
                    initial={"project": request.GET.get("project")})
    if request.method == "POST" and form.is_valid():
        post = form.save(commit=False)
        post.author = request.user
        post.save()
        messages.success(request, "Shared with your network.")
        return redirect("feed")
    return render(request, "core/compose.html", {"form": form, "categories": Category.choices})


@login_required
def notifications(request):
    since = timezone.now() - timedelta(days=30)
    incoming = (Friendship.objects.filter(to_user=request.user, status=Friendship.Status.PENDING)
                .select_related("from_user"))
    comments = (Comment.objects.filter(post__author=request.user, created__gte=since)
                .exclude(author=request.user).select_related("author", "post")[:30])
    inspired = (Post.objects.filter(author=request.user).annotate(n=Count("likes")).filter(n__gt=0)
                .order_by("-created")[:10])
    accepted = (Friendship.objects.filter(from_user=request.user, status=Friendship.Status.ACCEPTED)
                .select_related("to_user").order_by("-created")[:10])
    last_seen = request.session.get("notif_seen")
    request.session["notif_seen"] = timezone.now().isoformat()
    prefs = settings_for(request.user)
    live = [s for s in live_now() if s.host_id in friend_ids(request.user)] if prefs.notify_live else []
    if not prefs.notify_friend_requests:
        incoming, accepted = incoming.none(), []
    if not prefs.notify_comments:
        comments = []
    if not prefs.notify_inspires:
        inspired = []
    return render(request, "core/notifications.html", {
        "muted_all": not any([prefs.notify_live, prefs.notify_friend_requests, prefs.notify_comments, prefs.notify_inspires]),
        "live": live, "incoming": incoming, "comments": comments, "inspired": inspired, "accepted": accepted,
        "last_seen": last_seen,
    })


@login_required
@require_POST
def post_like(request, pk):
    post = get_object_or_404(Post, pk=pk)
    if post.likes.filter(id=request.user.id).exists():
        post.likes.remove(request.user)
    else:
        post.likes.add(request.user)
    return back_to(request, "feed")


@login_required
@require_POST
def post_comment(request, pk):
    post = get_object_or_404(Post, pk=pk)
    form = CommentForm(request.POST)
    if form.is_valid():
        c = form.save(commit=False)
        c.post, c.author = post, request.user
        c.save()
    return back_to(request, "feed")


@login_required
@require_POST
def post_delete(request, pk):
    post = get_object_or_404(Post, pk=pk, author=request.user)
    post.delete()
    messages.info(request, "Post deleted.")
    return back_to(request, "feed")


# ---------- projects & plans ----------

@login_required
def project_list(request):
    projects = request.user.projects.annotate(
        step_total=Count("steps"), step_done=Count("steps", filter=Q(steps__done=True)))
    return render(request, "core/project_list.html", {"projects": projects})


def explore(request):
    projects = Project.objects.filter(visibility=Project.Visibility.PUBLIC).select_related("owner")
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    if q:
        projects = projects.filter(Q(title__icontains=q) | Q(summary__icontains=q))
    if category in Category.values:
        projects = projects.filter(category=category)
    return render(request, "core/explore.html", {
        "projects": projects[:60], "q": q, "category": category, "categories": Category.choices})


@login_required
def project_create(request):
    form = ProjectForm(request.POST or None,
                       initial={"visibility": settings_for(request.user).default_project_visibility})
    if request.method == "POST" and form.is_valid():
        project = form.save(commit=False)
        project.owner = request.user
        project.save()
        messages.success(request, "Project created. Now add the first steps of your plan.")
        return redirect(project)
    return render(request, "core/project_form.html", {"form": form, "creating": True})


def project_detail(request, pk):
    project = get_object_or_404(Project.objects.select_related("owner"), pk=pk)
    if not project.can_view(request.user):
        raise Http404
    is_owner = project.owner == request.user
    step_form = PlanStepForm(request.POST or None) if is_owner else None
    if request.method == "POST" and is_owner and step_form.is_valid():
        step = step_form.save(commit=False)
        step.project = project
        step.save()
        project.save()  # bump "updated"
        return redirect(project)
    return render(request, "core/project_detail.html", {
        "project": project, "is_owner": is_owner, "step_form": step_form,
        "steps": project.steps.all(), "posts": project.posts.select_related("author")[:10],
    })


@login_required
def project_edit(request, pk):
    project = get_object_or_404(Project, pk=pk, owner=request.user)
    form = ProjectForm(request.POST or None, instance=project)
    if request.method == "POST" and form.is_valid():
        form.save()
        from .models import log_activity
        log_activity("project_edit", request.user, f"{request.user.username} updated project “{project.title}”", project.get_absolute_url())
        messages.success(request, "Project updated.")
        return redirect(project)
    return render(request, "core/project_form.html", {"form": form, "project": project})


@login_required
@require_POST
def project_delete(request, pk):
    project = get_object_or_404(Project, pk=pk, owner=request.user)
    project.delete()
    messages.info(request, f"Deleted “{project.title}”.")
    return redirect("project_list")


@login_required
@require_POST
def step_toggle(request, pk):
    step = get_object_or_404(PlanStep, pk=pk, project__owner=request.user)
    step.done = not step.done
    step.save()
    return redirect(step.project)


@login_required
@require_POST
def step_delete(request, pk):
    step = get_object_or_404(PlanStep, pk=pk, project__owner=request.user)
    project = step.project
    step.delete()
    return redirect(project)


# ---------- people & friends ----------

def profile(request, username):
    person = get_object_or_404(User.objects.select_related("profile"), username=username)
    if person.is_staff and not (request.user.is_authenticated and request.user.is_staff):
        raise Http404                    # administrator accounts have no public profile
    if request.user.is_authenticated and request.user != person and not request.user.is_staff:
        i_blocked = Block.objects.filter(blocker=request.user, blocked=person).exists()
        if i_blocked or is_blocked(request.user, person):
            return render(request, "core/profile_blocked.html", {"person": person, "i_blocked": i_blocked})
    projects = [p for p in person.projects.all() if p.can_view(request.user)]
    friendship = None
    if request.user.is_authenticated and request.user != person:
        friendship = friendship_between(request.user, person)
    return render(request, "core/profile.html", {
        "person": person, "projects": projects, "friendship": friendship,
        "posts": person.posts.select_related("project")[:20],
        "friend_count": len(friend_ids(person)),
        "person_prefs": settings_for(person),
    })


@login_required
def profile_edit(request):
    form = ProfileForm(request.POST or None, instance=request.user.profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile saved.")
        return redirect("profile", request.user.username)
    return render(request, "core/profile_edit.html", {"form": form})


@login_required
def people(request):
    q = request.GET.get("q", "").strip()
    users = (User.objects.filter(is_staff=False).exclude(id=request.user.id)
             .exclude(id__in=blocked_ids(request.user)).select_related("profile"))
    if q:
        users = users.filter(Q(username__icontains=q) | Q(first_name__icontains=q)
                             | Q(last_name__icontains=q) | Q(profile__headline__icontains=q))
    mine = friend_ids(request.user)
    incoming = Friendship.objects.filter(to_user=request.user, status=Friendship.Status.PENDING).select_related("from_user")
    return render(request, "core/people.html", {
        "users": users[:50], "q": q, "incoming": incoming,
        "friends": User.objects.filter(id__in=mine).select_related("profile"),
    })


@login_required
@require_POST
def friend_request(request, username):
    other = get_object_or_404(User, username=username, is_staff=False)
    if is_blocked(request.user, other) or settings_for(other).who_can_friend == "nobody":
        messages.error(request, f"{other.username} isn't accepting friend requests.")
    elif other != request.user and not friendship_between(request.user, other):
        Friendship.objects.create(from_user=request.user, to_user=other)
        messages.success(request, f"Friend request sent to {other.get_full_name() or other.username}.")
    return back_to(request, "profile", username)


@login_required
@require_POST
def friend_respond(request, pk, action):
    f = get_object_or_404(Friendship, pk=pk, to_user=request.user, status=Friendship.Status.PENDING)
    if action == "accept":
        f.status = Friendship.Status.ACCEPTED
        f.save()
        messages.success(request, f"You and {f.from_user.username} are now friends.")
    else:
        f.delete()
    return redirect("people")


@login_required
@require_POST
def friend_remove(request, username):
    other = get_object_or_404(User, username=username)
    f = friendship_between(request.user, other)
    if f:
        f.delete()
    return redirect("profile", username)
