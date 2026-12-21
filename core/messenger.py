"""Messenger: one-to-one and group chats, project sharing, and starting a video meeting from a chat."""
import secrets
import string
from datetime import datetime, timedelta, timezone as dt_timezone

from django.contrib import messages as flash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .models import (Conversation, Meeting, Membership, Message, Project, blocked_ids, can_message, friend_ids,
                     is_blocked, settings_for)

MAX_GROUP = 50


def conversations_for(user):
    """The user's chats, newest first, with an `unread` count on each."""
    return (Conversation.objects.filter(memberships__user=user)
            .annotate(unread=Count("messages", distinct=True, filter=Q(
                messages__created__gt=F("memberships__last_read")) & ~Q(messages__sender=user)))
            .prefetch_related("memberships__user")
            .order_by("-updated"))


def unread_total(user):
    return sum(c.unread for c in conversations_for(user))


def get_membership(user, pk):
    m = Membership.objects.select_related("conversation").filter(conversation_id=pk, user=user).first()
    if m is None:
        raise Http404
    return m


def new_meeting_code():
    letters = string.ascii_lowercase
    while True:
        code = "-".join("".join(secrets.choice(letters) for _ in range(n)) for n in (3, 4, 3))
        if not Meeting.objects.filter(code=code).exists():
            return code


def post_message(conv, sender, **fields):
    msg = Message.objects.create(conversation=conv, sender=sender, **fields)
    Conversation.objects.filter(pk=conv.pk).update(updated=msg.created)
    if sender:
        Membership.objects.filter(conversation=conv, user=sender).update(last_read=msg.created)
    return msg


ONLINE_SECONDS = 70      # "Active now" if we heard from them this recently
TYPING_SECONDS = 5


def ms(dt):
    return int(dt.timestamp() * 1000) if dt else None


def mark_delivered(user, conversation=None):
    """The user's app has fetched their chats: everything sent so far counts as delivered."""
    qs = Membership.objects.filter(user=user)
    if conversation is not None:
        qs = qs.filter(conversation=conversation)
    qs.update(last_delivered=timezone.now())


def status_for(request, conv):
    """Delivery/seen times and online status of the other members, respecting everyone's privacy settings."""
    mine = settings_for(request.user)
    now = timezone.now()
    out = []
    for m in conv.memberships.select_related("user__profile", "user__settings"):
        if m.user_id == request.user.id:
            continue
        theirs = settings_for(m.user)
        share_seen = mine.read_receipts and theirs.read_receipts          # like Instagram: both must allow it
        share_active = mine.show_active_status and theirs.show_active_status
        last_active = m.user.profile.last_active
        out.append({
            "name": m.user.username,
            "delivered": ms(m.last_delivered),
            "read": ms(m.last_read) if share_seen else None,
            "online": (last_active is not None and (now - last_active).total_seconds() < ONLINE_SECONDS) if share_active else None,
            "last_active": ms(last_active) if share_active else None,
            "typing": bool(m.typing_until and m.typing_until > now),
        })
    return out


def hidden_from(user):
    """Messages this user must not see: ones they deleted for themselves, and ones they unsent."""
    return Q(hidden_for=user) | Q(unsent=True, sender=user)


def render_messages(request, msgs):
    return "".join(render_to_string("core/_message.html", {"m": m, "user": request.user}, request=request) for m in msgs)


# ---------------- pages ----------------

@login_required
def inbox(request, pk=None):
    mark_delivered(request.user)
    convs = list(conversations_for(request.user))
    for c in convs:
        c.display = c.name_for(request.user)
        c.other = None if c.is_group else next(iter(c.other_members(request.user)), None)
        c.last = c.messages.exclude(hidden_from(request.user)).select_related("sender").last()
    active = msgs = None
    if pk is not None:
        membership = get_membership(request.user, pk)
        active = membership.conversation
        active.display = active.name_for(request.user)
        active.other = None if active.is_group else next(iter(active.other_members(request.user)), None)
        msgs = list(active.messages.exclude(hidden_from(request.user))
                    .select_related("sender", "project", "meeting").order_by("-id")[:80])[::-1]
        membership.last_read = timezone.now()
        membership.save(update_fields=["last_read"])
        for c in convs:
            if c.pk == active.pk:
                c.unread = 0
        active.members = [m.user for m in active.memberships.select_related("user__profile")]
    my_projects = request.user.projects.exclude(visibility=Project.Visibility.PRIVATE)[:20]
    return render(request, "core/messages.html", {
        "convs": convs, "active": active, "msgs": msgs, "my_projects": my_projects,
        "last_id": msgs[-1].id if msgs else 0, "now_ms": ms(timezone.now()),
        "status": status_for(request, active) if active else [],
    })


@login_required
def new_conversation(request):
    q = request.GET.get("q", "").strip()
    people = (User.objects.filter(is_staff=False).exclude(id=request.user.id)
              .exclude(id__in=blocked_ids(request.user)).select_related("profile"))
    friends = friend_ids(request.user)
    if q:
        people = people.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    people = sorted(people[:60], key=lambda u: (u.id not in friends, u.username))

    if request.method == "POST":
        picked = list(User.objects.filter(username__in=request.POST.getlist("members"), is_staff=False)
                      .exclude(id=request.user.id)[:MAX_GROUP])
        chosen = [u for u in picked if can_message(request.user, u)]
        skipped = [u.username for u in picked if u not in chosen]
        if skipped:
            flash.info(request, f"Not added (their privacy settings don't allow it): {', '.join(skipped)}")
        if not chosen:
            flash.error(request, "Pick at least one person.")
            return redirect("new_conversation")
        if len(chosen) == 1 and not request.POST.get("title", "").strip():
            return redirect("dm_with", chosen[0].username)
        conv = Conversation.objects.create(is_group=True, created_by=request.user,
                                           title=request.POST.get("title", "").strip()[:80])
        for u in [request.user, *chosen]:
            Membership.objects.create(conversation=conv, user=u)
        post_message(conv, None, kind=Message.Kind.SYSTEM,
                     body=f"{request.user.username} created the group")
        return redirect(conv)
    return render(request, "core/messages_new.html", {"people": people, "friends": friends, "q": q})


@login_required
def dm_with(request, username):
    other = get_object_or_404(User, username=username, is_staff=False)
    if other == request.user:
        return redirect("inbox")
    conv = (Conversation.objects.filter(is_group=False, memberships__user=request.user)
            .filter(memberships__user=other).first())
    if is_blocked(request.user, other) or (conv is None and not can_message(request.user, other)):
        flash.error(request, f"You can't message {other.username} because of their privacy settings.")
        return redirect("profile", other.username)
    if conv is None:
        conv = Conversation.objects.create(is_group=False, created_by=request.user)
        Membership.objects.create(conversation=conv, user=request.user)
        Membership.objects.create(conversation=conv, user=other)
    return redirect(conv)


@login_required
@require_POST
def send(request, pk):
    """Send a text message or share a project. Works from JS (returns JSON) and as a plain form."""
    conv = get_membership(request.user, pk).conversation
    if not conv.is_group and any(is_blocked(request.user, u) for u in conv.other_members(request.user)):
        return HttpResponseBadRequest("blocked")
    body = request.POST.get("body", "").strip()[:4000]
    project = None
    if request.POST.get("project"):
        project = Project.objects.filter(pk=request.POST["project"]).first()
        if not project or not project.can_view(request.user):
            return HttpResponseBadRequest("project not visible")
    if not body and not project:
        return HttpResponseBadRequest("empty")
    msg = post_message(conv, request.user, body=body, project=project,
                       kind=Message.Kind.PROJECT if project else Message.Kind.TEXT)
    Membership.objects.filter(conversation=conv, user=request.user).update(typing_until=None)
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"id": msg.id, "html": render_messages(request, [msg])})
    return redirect(conv)


@login_required
@require_GET
def poll(request, pk):
    """Called every ~1.5 s by an open chat: new messages, edited/unsent ones, who's typing, and message status."""
    membership = get_membership(request.user, pk)
    conv = membership.conversation
    now = timezone.now()
    after = int(request.GET.get("after") or 0)
    since = int(request.GET.get("since") or 0)
    new = list(conv.messages.filter(id__gt=after).select_related("sender", "project", "meeting")[:100])
    newest = new[-1].id if new else after
    hidden = set(conv.messages.filter(hidden_from(request.user), id__gt=after).values_list("id", flat=True))
    msgs = [m for m in new if m.id not in hidden]

    membership.last_delivered = now
    fields = ["last_delivered"]
    if request.GET.get("visible") == "1":        # the chat is on screen, so the user has seen everything
        membership.last_read = now
        fields.append("last_read")
    membership.save(update_fields=fields)

    changed = []
    if since:
        since_dt = datetime.fromtimestamp(since / 1000, tz=dt_timezone.utc)
        for m in conv.messages.filter(id__lte=after, changed__gt=since_dt).select_related("sender", "project", "meeting"):
            if (m.unsent and m.sender_id == request.user.id) or m.hidden_for.filter(pk=request.user.pk).exists():
                changed.append({"id": m.id, "gone": True})        # deleted for this user: remove it from the screen
            else:
                changed.append({"id": m.id, "html": render_messages(request, [m])})

    return JsonResponse({
        "html": render_messages(request, msgs), "last": newest,
        "changed": changed, "status": status_for(request, conv), "now": ms(now),
        "unread_total": unread_total(request.user),
    })


@login_required
@require_POST
def typing(request, pk):
    membership = get_membership(request.user, pk)
    on = request.POST.get("typing") == "1"
    membership.typing_until = timezone.now() + timedelta(seconds=TYPING_SECONDS) if on else None
    membership.save(update_fields=["typing_until"])
    return HttpResponse(status=204)


def _own_message(request, pk, mid):
    get_membership(request.user, pk)
    msg = Message.objects.filter(pk=mid, conversation_id=pk, sender=request.user).select_related("sender").first()
    if msg is None:
        raise Http404
    return msg


@login_required
@require_POST
def edit_message(request, pk, mid):
    msg = _own_message(request, pk, mid)
    body = request.POST.get("body", "").strip()[:4000]
    if not msg.can_edit(request.user):
        return HttpResponseBadRequest(f"Messages can only be edited for {Message.EDIT_WINDOW_MINUTES} minutes.")
    if not body:
        return HttpResponseBadRequest("empty")
    if body != msg.body:
        msg.body, msg.edited = body, timezone.now()
        msg.changed = msg.edited
        msg.save(update_fields=["body", "edited", "changed"])
    return JsonResponse({"id": msg.id, "html": render_messages(request, [msg])})


@login_required
@require_POST
def unsend_message(request, pk, mid):
    msg = _own_message(request, pk, mid)
    if not msg.unsent:
        msg.unsent, msg.body, msg.project = True, "", None
        msg.changed = timezone.now()
        msg.save(update_fields=["unsent", "body", "project", "changed"])
    msg.hidden_for.add(request.user)          # the sender no longer sees it at all; others see "… unsent a message"
    return JsonResponse({"id": msg.id, "gone": True})


@login_required
@require_POST
def delete_for_me(request, pk, mid):
    """Remove a message from your own chat only. Everyone else still sees it."""
    get_membership(request.user, pk)
    msg = Message.objects.filter(pk=mid, conversation_id=pk).exclude(kind=Message.Kind.SYSTEM).first()
    if msg is None:
        raise Http404
    msg.hidden_for.add(request.user)
    Message.objects.filter(pk=msg.pk).update(changed=timezone.now())   # so your other open tabs remove it too
    return JsonResponse({"id": msg.id, "gone": True})


@login_required
@require_GET
def unread(request):
    mark_delivered(request.user)     # any page of the app counts as "delivered"
    return JsonResponse({"unread": unread_total(request.user)})


@login_required
@require_POST
def add_members(request, pk):
    conv = get_membership(request.user, pk).conversation
    if not conv.is_group:
        raise Http404
    existing = set(conv.memberships.values_list("user_id", flat=True))
    added = []
    for u in User.objects.filter(username__in=request.POST.getlist("members")).exclude(id__in=existing):
        if not can_message(request.user, u):
            continue
        if len(existing) + len(added) >= MAX_GROUP:
            break
        Membership.objects.create(conversation=conv, user=u)
        added.append(u.username)
    if added:
        post_message(conv, None, kind=Message.Kind.SYSTEM, body=f"{request.user.username} added {', '.join(added)}")
    return redirect(conv)


@login_required
@require_POST
def leave(request, pk):
    membership = get_membership(request.user, pk)
    conv = membership.conversation
    if not conv.is_group:
        raise Http404
    membership.delete()
    if conv.memberships.exists():
        post_message(conv, None, kind=Message.Kind.SYSTEM, body=f"{request.user.username} left the group")
    else:
        conv.delete()
    flash.info(request, "You left the group.")
    return redirect("inbox")


@login_required
@require_POST
def rename(request, pk):
    conv = get_membership(request.user, pk).conversation
    title = request.POST.get("title", "").strip()[:80]
    if conv.is_group and title and title != conv.title:
        conv.title = title
        conv.save(update_fields=["title"])
        post_message(conv, None, kind=Message.Kind.SYSTEM, body=f"{request.user.username} renamed the group to “{title}”")
    return redirect(conv)


@login_required
@require_POST
def start_call(request, pk):
    """Create a meeting for this chat, post the invite in the chat, and take the caller to the room."""
    conv = get_membership(request.user, pk).conversation
    if conv.is_group:
        title = f"{conv.title or 'Group'} call"
    else:
        title = " & ".join(sorted(m.user.username for m in conv.memberships.select_related("user")))
    meeting = Meeting.objects.create(code=new_meeting_code(), host=request.user, conversation=conv, title=title)
    post_message(conv, request.user, kind=Message.Kind.MEETING, meeting=meeting, body="started a video call")
    return redirect(meeting)
