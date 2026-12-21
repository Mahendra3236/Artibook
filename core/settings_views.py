"""The Settings page: account, privacy, notifications, meetings, appearance, blocking, security and your data."""
import json

from django import forms
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import ProfileForm, ProfileLinkFormSet
from .models import (Block, Comment, Message, UserSettings, friend_ids, friendship_between, settings_for)

ACCENTS = [("violet", "Violet", "#7c7cff"), ("blue", "Ocean", "#38bdf8"), ("green", "Mint", "#34d399"),
           ("orange", "Sunset", "#fb923c"), ("pink", "Blossom", "#f472b6"), ("gold", "Gold", "#fbbf24")]
TEXT_SIZES = [("small", "Small"), ("normal", "Default"), ("large", "Large")]

# (slug, title, icon, short description) — the left-hand menu
SECTIONS = [
    ("account", "Account", "people", "Name, username and email"),
    ("profile", "Profile", "pen", "Photo, bio, social media and links"),
    ("password", "Password", "lock", "Change your password"),
    ("privacy", "Privacy", "shield", "Who can see and contact you"),
    ("notifications", "Notifications", "bulb", "Choose what you're told about"),
    ("meetings", "Meetings & video", "video", "Camera, microphone and meeting defaults"),
    ("appearance", "Appearance", "spark", "Colour, text size and motion"),
    ("app", "Install the app", "download", "Use Artibook like an app on your phone or computer"),
    ("blocked", "Blocking", "block", "People you've blocked"),
    ("security", "Security & login", "key", "Where you're logged in"),
    ("data", "Your information", "folder", "Download or delete your data"),
]
TITLES = {s[0]: s[1] for s in SECTIONS}


class AccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email"]
        help_texts = {"username": "Your profile link is /u/<username>/. Letters, digits and @/./+/-/_ only."}

    def clean_username(self):
        name = self.cleaned_data["username"]
        if User.objects.exclude(pk=self.instance.pk).filter(username__iexact=name).exists():
            raise forms.ValidationError("That username is taken.")
        return name


class PrivacyForm(forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = ["default_project_visibility", "who_can_message", "who_can_friend", "show_friend_list", "show_in_suggestions",
                  "read_receipts", "show_active_status"]
        labels = {
            "default_project_visibility": "Default visibility for new projects",
            "who_can_message": "Who can message you",
            "who_can_friend": "Who can send you friend requests",
            "show_friend_list": "Show my friend count on my profile",
            "show_in_suggestions": "Suggest me to other people in “Builders to know”",
            "read_receipts": "Show read receipts (“Seen”) in Messages",
            "show_active_status": "Show when I'm active (“Active now”)",
        }
        help_texts = {
            "default_project_visibility": "You can still change it on each project.",
            "who_can_message": "People you already chat with can keep replying.",
            "read_receipts": "If you turn this off, you also won't see when others have seen your messages.",
            "show_active_status": "If you turn this off, you also won't see when others are active.",
        }


class NotificationForm(forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = ["notify_comments", "notify_inspires", "notify_friend_requests", "notify_live", "notify_messages"]
        labels = {
            "notify_comments": "Comments on my posts",
            "notify_inspires": "When people are inspired by my posts",
            "notify_friend_requests": "Friend requests and accepted requests",
            "notify_live": "When friends go live",
            "notify_messages": "Unread message count in the top bar",
        }


class MeetingForm(forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = ["meet_join_muted", "meet_join_camera_off", "meet_mirror_video", "meet_hd_video",
                  "meet_noise_suppression", "meet_show_names", "meet_join_sound", "meet_access"]
        labels = {
            "meet_join_muted": "Mute my microphone when joining a meeting",
            "meet_join_camera_off": "Turn off my camera when joining a meeting",
            "meet_mirror_video": "Mirror my video (only for me)",
            "meet_hd_video": "Send HD video (720p) when my connection allows",
            "meet_noise_suppression": "Reduce background noise",
            "meet_show_names": "Show participant names on video tiles",
            "meet_join_sound": "Play a sound when someone joins or leaves",
            "meet_access": "Who can join meetings I host",
        }
        help_texts = {
            "meet_hd_video": "Turn off to save data on slow or mobile connections.",
            "meet_access": "“Only my friends and chat members” also stops strangers who get your link.",
        }


class AppearanceForm(forms.ModelForm):
    theme = forms.ChoiceField(choices=UserSettings.Theme.choices, widget=forms.RadioSelect)
    accent = forms.ChoiceField(choices=[(a, n) for a, n, _ in ACCENTS], widget=forms.RadioSelect)
    text_size = forms.ChoiceField(choices=TEXT_SIZES, widget=forms.RadioSelect)

    class Meta:
        model = UserSettings
        fields = ["theme", "accent", "text_size", "reduce_motion"]
        labels = {"theme": "Theme", "reduce_motion": "Reduce animations", "accent": "Accent colour", "text_size": "Text size"}
        help_texts = {"reduce_motion": "Turns off moving backgrounds, pop-ins and other motion."}


class DeleteAccountForm(forms.Form):
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
                               label="Type your password to confirm")
    confirm = forms.BooleanField(label="I understand this permanently deletes my account, projects, posts and messages.")

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        if not self.user.check_password(self.cleaned_data["password"]):
            raise forms.ValidationError("That password isn't right.")
        return self.cleaned_data["password"]


SETTINGS_FORMS = {"privacy": PrivacyForm, "notifications": NotificationForm, "meetings": MeetingForm,
                  "appearance": AppearanceForm}


def other_sessions(user, current_key):
    """Session rows that belong to this user, apart from the one in use now."""
    out = []
    for s in Session.objects.filter(expire_date__gt=timezone.now()):
        if s.session_key != current_key and str(s.get_decoded().get("_auth_user_id")) == str(user.pk):
            out.append(s)
    return out


@login_required
def settings_page(request, section=None):
    if section is None:
        return render(request, "core/settings.html", {"sections": SECTIONS, "section": None})
    if section not in TITLES:
        raise Http404
    user, prefs = request.user, settings_for(request.user)
    ctx = {"sections": SECTIONS, "section": section, "title": TITLES[section]}
    data = request.POST if request.method == "POST" else None

    if section == "account":
        form = AccountForm(data, instance=user)
    elif section == "profile":
        form = ProfileForm(data, request.FILES or None, instance=user.profile)
        ctx["links"] = ProfileLinkFormSet(data, instance=user.profile, prefix="links")
    elif section == "password":
        form = PasswordChangeForm(user, data)
    elif section in SETTINGS_FORMS:
        form = SETTINGS_FORMS[section](data, instance=prefs)
        if section == "appearance":
            ctx["accents"] = ACCENTS
    elif section == "data":
        form = DeleteAccountForm(user, data)
        ctx["counts"] = {"projects": user.projects.count(), "posts": user.posts.count(),
                         "messages": Message.objects.filter(sender=user).count()}
    else:
        form = None

    if section == "blocked":
        ctx["blocks"] = Block.objects.filter(blocker=user).select_related("blocked")
    if section == "security":
        ctx["other_sessions"] = len(other_sessions(user, request.session.session_key))
        ctx["last_login"] = user.last_login
        ctx["joined"] = user.date_joined

    links_ok = section != "profile" or ctx["links"].is_valid()
    if form is not None and request.method == "POST" and form.is_valid() and links_ok:
        if section == "profile":
            ctx["links"].save()
        if section == "data":
            user.delete()
            logout(request)
            messages.info(request, "Your account has been deleted. We're sorry to see you go.")
            return redirect("landing")
        form.save()
        from .models import log_activity
        log_activity("settings", user, f"{user.username} changed {TITLES[section].lower()} settings")
        if section == "password":
            update_session_auth_hash(request, form.user)   # stay logged in here
            messages.success(request, "Password changed.")
        else:
            messages.success(request, f"{TITLES[section]} settings saved.")
        return redirect("settings_section", section)

    ctx["form"] = form
    return render(request, "core/settings.html", ctx)


@login_required
@require_POST
def set_theme(request):
    """Quick theme switch from the ⋯ menu (no page reload needed)."""
    theme = request.POST.get("theme")
    if theme not in UserSettings.Theme.values:
        return HttpResponse(status=400)
    prefs = settings_for(request.user)
    prefs.theme = theme
    prefs.save(update_fields=["theme"])
    if request.headers.get("x-requested-with") == "fetch":
        return HttpResponse(status=204)
    return redirect("settings_section", "appearance")


@login_required
@require_POST
def logout_other_sessions(request):
    sessions = other_sessions(request.user, request.session.session_key)
    for s in sessions:
        s.delete()
    messages.success(request, f"Logged out of {len(sessions)} other session{'s' if len(sessions) != 1 else ''}.")
    return redirect("settings_section", "security")


@login_required
def download_data(request):
    u = request.user
    data = {
        "exported": timezone.now().isoformat(),
        "account": {"username": u.username, "first_name": u.first_name, "last_name": u.last_name,
                    "email": u.email, "joined": u.date_joined.isoformat()},
        "profile": {"headline": u.profile.headline, "bio": u.profile.bio, "location": u.profile.location,
                    "website": u.profile.website, "photo": u.profile.photo.name or None,
                    "social": {label: url for _, label, url in u.profile.social_links()},
                    "links": [{"name": l.label, "url": l.url} for l in u.profile.links.all()]},
        "projects": [{"title": p.title, "summary": p.summary, "description": p.description, "category": p.category,
                      "stage": p.stage, "visibility": p.visibility, "created": p.created.isoformat(),
                      "plan": [{"title": s.title, "notes": s.notes, "done": s.done,
                                "due": s.due_date.isoformat() if s.due_date else None} for s in p.steps.all()]}
                     for p in u.projects.all()],
        "posts": [{"body": p.body, "category": p.category, "created": p.created.isoformat(),
                   "media": p.media.name or None} for p in u.posts.all()],
        "comments": [{"body": c.body, "on_post": c.post_id, "created": c.created.isoformat()}
                     for c in Comment.objects.filter(author=u)],
        "messages_sent": [{"conversation": m.conversation_id, "body": m.body, "created": m.created.isoformat()}
                          for m in Message.objects.filter(sender=u)],
        "friends": sorted(User.objects.filter(id__in=friend_ids(u)).values_list("username", flat=True)),
    }
    resp = HttpResponse(json.dumps(data, indent=2, ensure_ascii=False), content_type="application/json")
    resp["Content-Disposition"] = f'attachment; filename="artibook-{u.username}-data.json"'
    return resp


@login_required
@require_POST
def block_user(request, username):
    other = get_object_or_404(User, username=username)
    if other != request.user:
        Block.objects.get_or_create(blocker=request.user, blocked=other)
        f = friendship_between(request.user, other)
        if f:
            f.delete()
        messages.info(request, f"You blocked {other.username}. They can't message you, see your posts or add you.")
    return redirect("profile", username)


@login_required
@require_POST
def unblock_user(request, username):
    Block.objects.filter(blocker=request.user, blocked__username=username).delete()
    messages.success(request, f"You unblocked {username}.")
    nxt = request.POST.get("next")
    return redirect("settings_section", "blocked") if nxt == "settings" else redirect("profile", username)
