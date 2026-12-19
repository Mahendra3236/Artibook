"""Live video for Artibook.

Video goes browser-to-browser with WebRTC: the host's browser sends its camera (or screen)
straight to each viewer. Django only passes the short "handshake" messages between them
(offer / answer / ice) and the live chat, using simple polling, so no extra server is needed.
"""
import json
import secrets
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .models import LiveComment, LiveSignal, LiveStream, LiveViewer, Project, blocked_ids, friend_ids

SIGNAL_KINDS = {"hello", "offer", "answer", "ice", "bye"}
MAX_PAYLOAD = 20_000


class GoLiveForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].widget.attrs["placeholder"] = "e.g. Building the SolarPack prototype"
        self.fields["project"].required = False
        self.fields["project"].empty_label = "No linked project"
        self.fields["project"].queryset = Project.objects.filter(owner=user).exclude(
            visibility=Project.Visibility.PRIVATE)

    class Meta:
        model = LiveStream
        fields = ["title", "category", "project"]


def live_now():
    cutoff = timezone.now() - timedelta(seconds=30)
    return LiveStream.objects.filter(ended__isnull=True, host_seen__gte=cutoff).select_related("host", "project")


# ---------- pages ----------

@login_required
def live_list(request):
    hidden = blocked_ids(request.user)
    streams = [s for s in live_now() if s.host_id not in hidden]
    friends = friend_ids(request.user)
    streams.sort(key=lambda s: (s.host_id not in friends, -s.started.timestamp()))
    recent = (LiveStream.objects.filter(ended__isnull=False).select_related("host")[:8])
    mine = LiveStream.objects.filter(host=request.user, ended__isnull=True).first()
    return render(request, "core/live_list.html", {"streams": streams, "recent": recent, "mine": mine})


@login_required
def live_start(request):
    current = LiveStream.objects.filter(host=request.user, ended__isnull=True).first()
    if current and current.is_live:
        return redirect(current)
    form = GoLiveForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        LiveStream.objects.filter(host=request.user, ended__isnull=True).update(ended=timezone.now())
        stream = form.save(commit=False)
        stream.host = request.user
        stream.save()
        return redirect(stream)
    return render(request, "core/live_start.html", {"form": form})


@login_required
def live_watch(request, pk):
    stream = get_object_or_404(LiveStream.objects.select_related("host", "project"), pk=pk)
    is_host = stream.host == request.user
    return render(request, "core/live_watch.html", {
        "stream": stream, "is_host": is_host,
        "comments": stream.comments.select_related("author").order_by("-id")[:30][::-1],
        "show_project": stream.project and stream.project.can_view(request.user),
    })


@login_required
@require_POST
def live_end(request, pk):
    stream = get_object_or_404(LiveStream, pk=pk, host=request.user)
    if stream.ended is None:
        stream.ended = timezone.now()
        stream.save(update_fields=["ended"])
    stream.signals.all().delete()
    messages.success(request, "Your live has ended. Thanks for streaming!")
    return redirect("live_list")


# ---------- JSON API used by live.js ----------

def _body(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return None


@login_required
@require_POST
def api_join(request, pk):
    stream = get_object_or_404(LiveStream, pk=pk)
    if stream.host == request.user:
        return HttpResponseBadRequest("host cannot join as viewer")
    if not stream.is_live:
        return JsonResponse({"ended": True})
    viewer = LiveViewer.objects.create(stream=stream, user=request.user, key=secrets.token_hex(12))
    LiveSignal.objects.create(stream=stream, viewer=viewer, to_host=True, kind="hello",
                              payload=json.dumps({"name": request.user.username}))
    return JsonResponse({"viewer": viewer.key})


@login_required
@require_POST
def api_signal(request, pk):
    stream = get_object_or_404(LiveStream, pk=pk)
    data = _body(request)
    if not data or data.get("kind") not in SIGNAL_KINDS or len(json.dumps(data.get("payload"))) > MAX_PAYLOAD:
        return HttpResponseBadRequest("bad signal")
    viewer = LiveViewer.objects.filter(stream=stream, key=str(data.get("viewer", ""))).first()
    if viewer is None:
        raise Http404
    if stream.host == request.user:
        to_host = False
    elif viewer.user == request.user:
        to_host = True
    else:
        raise Http404
    LiveSignal.objects.create(stream=stream, viewer=viewer, to_host=to_host, kind=data["kind"],
                              payload=json.dumps(data.get("payload")))
    return JsonResponse({"ok": True})


@login_required
@require_GET
def api_poll(request, pk):
    stream = get_object_or_404(LiveStream, pk=pk)
    now = timezone.now()
    after = int(request.GET.get("after") or 0)
    chat_after = int(request.GET.get("chat_after") or 0)

    if stream.host == request.user:
        if stream.ended is None:
            LiveStream.objects.filter(pk=pk).update(host_seen=now)
        signals = stream.signals.filter(to_host=True, id__gt=after).select_related("viewer")
    else:
        viewer = LiveViewer.objects.filter(stream=stream, key=request.GET.get("viewer", ""), user=request.user).first()
        if viewer is None:
            signals = LiveSignal.objects.none()
        else:
            LiveViewer.objects.filter(pk=viewer.pk).update(last_seen=now)
            signals = viewer.signals.filter(to_host=False, id__gt=after)

    # tidy up old handshake messages now and then
    LiveSignal.objects.filter(stream=stream, created__lt=now - timedelta(minutes=3)).delete()

    out_signals = [{"id": s.id, "kind": s.kind, "viewer": s.viewer.key, "payload": json.loads(s.payload or "null")}
                   for s in signals[:200]]
    chat = [{"id": c.id, "user": c.author.username, "body": c.body}
            for c in stream.comments.filter(id__gt=chat_after).select_related("author")[:50]]
    watching = stream.viewers.filter(last_seen__gte=now - timedelta(seconds=15)).values("user").distinct().count()
    return JsonResponse({"signals": out_signals, "chat": chat, "watching": watching,
                         "live": stream.is_live, "ended": stream.ended is not None})


@login_required
@require_POST
def api_chat(request, pk):
    stream = get_object_or_404(LiveStream, pk=pk)
    data = _body(request) or {}
    body = str(data.get("body", "")).strip()[:300]
    if not body or stream.ended:
        return HttpResponseBadRequest("empty")
    c = LiveComment.objects.create(stream=stream, author=request.user, body=body)
    return JsonResponse({"id": c.id})
