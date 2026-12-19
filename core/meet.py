"""Video meetings: group video calls anyone can join with the link.

Every participant connects directly to every other participant with WebRTC (a "mesh").
Django relays the handshake messages, the participant list and the meeting chat.
A mesh works well for small meetings (up to about 6-8 people with video).
"""
import json
import re
import secrets
from datetime import timedelta

from django.contrib import messages as flash
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .messenger import new_meeting_code
from .models import (Meeting, MeetingChat, MeetingPeer, MeetingSignal, UserSettings, are_friends, is_blocked,
                     settings_for)

SIGNAL_KINDS = {"offer", "answer", "ice"}
MAX_PAYLOAD = 20_000
MAX_PEOPLE = 12
ACTIVE_SECONDS = 15


def active_peers(meeting):
    cutoff = timezone.now() - timedelta(seconds=ACTIVE_SECONDS)
    return meeting.peers.filter(left=False, last_seen__gte=cutoff).select_related("user")


def may_join(user, meeting):
    """The host's "who can join meetings I host" setting, plus blocks."""
    if user == meeting.host:
        return True
    if is_blocked(user, meeting.host):
        return False
    if settings_for(meeting.host).meet_access == UserSettings.MeetingAccess.FRIENDS:
        in_chat = meeting.conversation and meeting.conversation.memberships.filter(user=user).exists()
        return bool(in_chat) or are_friends(user, meeting.host)
    return True


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return None


def _peer(request, meeting, key):
    peer = MeetingPeer.objects.filter(meeting=meeting, key=str(key or ""), user=request.user).first()
    if peer is None:
        raise Http404
    return peer


# ---------------- pages ----------------

@login_required
def meet_home(request):
    if request.method == "POST":
        if request.POST.get("action") == "join":
            raw = request.POST.get("code", "").strip().lower()
            m = re.search(r"([a-z]{3}-[a-z]{4}-[a-z]{3})", raw)
            if not m or not Meeting.objects.filter(code=m.group(1)).exists():
                flash.error(request, "We couldn't find a meeting with that code or link.")
                return redirect("meet_home")
            return redirect("meet_room", m.group(1))
        meeting = Meeting.objects.create(code=new_meeting_code(), host=request.user,
                                         title=request.POST.get("title", "").strip()[:100])
        return redirect(meeting)
    mine = Meeting.objects.filter(host=request.user)[:10]
    joined = (Meeting.objects.filter(peers__user=request.user).exclude(host=request.user)
              .distinct().select_related("host")[:10])
    for m in list(mine) + list(joined):
        m.live_count = active_peers(m).values("user").distinct().count()
    return render(request, "core/meet_home.html", {"mine": mine, "joined": joined})


@login_required
def meet_room(request, code):
    meeting = get_object_or_404(Meeting.objects.select_related("host", "conversation"), code=code)
    if not may_join(request.user, meeting):
        return render(request, "core/meet_private.html", {"meeting": meeting}, status=403)
    link = request.build_absolute_uri(meeting.get_absolute_url())
    return render(request, "core/meet_room.html", {
        "meeting": meeting, "is_host": meeting.host == request.user, "link": link,
        "in_call": active_peers(meeting).count(), "prefs": settings_for(request.user),
    })


@login_required
@require_POST
def meet_end(request, code):
    meeting = get_object_or_404(Meeting, code=code, host=request.user)
    if meeting.ended is None:
        meeting.ended = timezone.now()
        meeting.save(update_fields=["ended"])
        meeting.signals.all().delete()
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": True})
    flash.info(request, "Meeting ended for everyone.")
    return redirect("meet_home")


# ---------------- JSON API (used by meet.js) ----------------

@login_required
@require_POST
def api_join(request, code):
    meeting = get_object_or_404(Meeting, code=code)
    if meeting.ended:
        return JsonResponse({"ended": True})
    if not may_join(request.user, meeting):
        return JsonResponse({"private": True}, status=403)
    peers = list(active_peers(meeting))
    if len({p.user_id for p in peers} | {request.user.id}) > MAX_PEOPLE:
        return JsonResponse({"full": True})
    data = _json(request) or {}
    me = MeetingPeer.objects.create(meeting=meeting, user=request.user, key=secrets.token_hex(12),
                                    mic=bool(data.get("mic", True)), cam=bool(data.get("cam", True)))
    # the newcomer calls everyone who is already in the room
    return JsonResponse({"peer": me.key, "peers": [p.key for p in peers]})


@login_required
@require_POST
def api_signal(request, code):
    meeting = get_object_or_404(Meeting, code=code)
    data = _json(request)
    if not data or data.get("kind") not in SIGNAL_KINDS or len(json.dumps(data.get("payload"))) > MAX_PAYLOAD:
        return HttpResponseBadRequest("bad signal")
    me = _peer(request, meeting, data.get("from"))
    to = MeetingPeer.objects.filter(meeting=meeting, key=str(data.get("to", ""))).first()
    if to is None:
        raise Http404
    MeetingSignal.objects.create(meeting=meeting, sender=me, receiver=to, kind=data["kind"],
                                 payload=json.dumps(data.get("payload")))
    return JsonResponse({"ok": True})


@login_required
@require_GET
def api_poll(request, code):
    meeting = get_object_or_404(Meeting, code=code)
    me = _peer(request, meeting, request.GET.get("peer"))
    now = timezone.now()
    g = request.GET
    MeetingPeer.objects.filter(pk=me.pk).update(
        last_seen=now, mic=g.get("mic") == "1", cam=g.get("cam") == "1",
        sharing=g.get("share") == "1", hand=g.get("hand") == "1")
    after = int(g.get("after") or 0)
    chat_after = int(g.get("chat_after") or 0)
    signals = [{"id": s.id, "from": s.sender.key, "kind": s.kind, "payload": json.loads(s.payload or "null")}
               for s in me.inbox.filter(id__gt=after).select_related("sender")[:300]]
    MeetingSignal.objects.filter(meeting=meeting, created__lt=now - timedelta(minutes=3)).delete()
    peers = [{"key": p.key, "name": p.user.username, "mic": p.mic, "cam": p.cam, "share": p.sharing,
              "hand": p.hand, "host": p.user_id == meeting.host_id}
             for p in active_peers(meeting) if p.pk != me.pk]
    chat = [{"id": c.id, "user": c.user.username, "body": c.body}
            for c in meeting.chat.filter(id__gt=chat_after).select_related("user")[:100]]
    return JsonResponse({"signals": signals, "peers": peers, "chat": chat, "ended": meeting.ended is not None})


@login_required
@require_POST
def api_leave(request, code):
    meeting = get_object_or_404(Meeting, code=code)
    data = _json(request) or {}
    MeetingPeer.objects.filter(meeting=meeting, key=str(data.get("peer", "")), user=request.user).update(left=True)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_chat(request, code):
    meeting = get_object_or_404(Meeting, code=code)
    body = str((_json(request) or {}).get("body", "")).strip()[:500]
    if not body or meeting.ended:
        return HttpResponseBadRequest("empty")
    c = MeetingChat.objects.create(meeting=meeting, user=request.user, body=body)
    return JsonResponse({"id": c.id})
