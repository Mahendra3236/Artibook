from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse

User = settings.AUTH_USER_MODEL


class Category(models.TextChoices):
    IDEA = "idea", "Idea"
    INNOVATION = "innovation", "Innovation"
    BUSINESS = "business", "Business"
    STARTUP = "startup", "Startup"
    TECH = "tech", "Technology"
    DESIGN = "design", "Design"
    MARKETING = "marketing", "Marketing"
    FINANCE = "finance", "Finance"
    IMPACT = "impact", "Social impact"
    GREEN = "green", "Sustainability"
    EDUCATION = "education", "Education"
    HEALTH = "health", "Health"


CATEGORY_EMOJI = {
    "idea": "💡", "innovation": "⚡", "business": "💼", "startup": "🚀", "tech": "💻", "design": "🎨",
    "marketing": "📣", "finance": "💰", "impact": "🤝", "green": "🌱", "education": "🎓", "health": "🩺",
}


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    headline = models.CharField(max_length=120, blank=True, help_text="e.g. Founder at GreenGrid")
    bio = models.TextField(blank=True)
    location = models.CharField(max_length=80, blank=True)
    website = models.URLField(blank=True)
    last_active = models.DateTimeField(null=True, blank=True)   # for "Active now" in Messenger
    photo = models.FileField(upload_to="avatars/%Y/%m/", blank=True)

    # social media (full links)
    linkedin = models.URLField(blank=True)
    github = models.URLField(blank=True)
    x_twitter = models.URLField("X (Twitter)", blank=True)
    instagram = models.URLField(blank=True)
    facebook = models.URLField(blank=True)
    youtube = models.URLField(blank=True)
    show_github = models.BooleanField("Show my GitHub repositories on my profile", default=True)

    SOCIALS = [("linkedin", "LinkedIn"), ("github", "GitHub"), ("x_twitter", "X"), ("instagram", "Instagram"),
               ("facebook", "Facebook"), ("youtube", "YouTube")]

    def __str__(self):
        return f"Profile of {self.user}"

    @property
    def github_username(self):
        """'https://github.com/lia-codes' -> 'lia-codes' (None if it isn't a GitHub profile link)."""
        import re
        m = re.match(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9-]{1,39})/?$", self.github or "")
        return m.group(1) if m else None

    def social_links(self):
        return [(field, label, getattr(self, field)) for field, label in self.SOCIALS if getattr(self, field)]

    def get_absolute_url(self):
        return reverse("profile", args=[self.user.username])


class ProfileLink(models.Model):
    """Extra links on a profile: portfolio, pitch deck, store, blog..."""
    MAX = 5
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="links")
    label = models.CharField(max_length=40)
    url = models.URLField()
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.label


@receiver(models.signals.post_delete, sender=Profile)
def delete_profile_photo(sender, instance, **kwargs):
    if instance.photo:
        instance.photo.delete(save=False)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(user=instance)


class Project(models.Model):
    class Stage(models.TextChoices):
        IDEA = "idea", "Just an idea"
        PLANNING = "planning", "Planning"
        BUILDING = "building", "Building"
        LAUNCHED = "launched", "Launched"

    class Visibility(models.TextChoices):
        PRIVATE = "private", "Only me"
        FRIENDS = "friends", "Friends"
        PUBLIC = "public", "Everyone"

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="projects")
    title = models.CharField(max_length=120)
    summary = models.CharField(max_length=200, help_text="One sentence pitch")
    description = models.TextField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.IDEA)
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.IDEA)
    visibility = models.CharField(max_length=20, choices=Visibility.choices, default=Visibility.PRIVATE)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("project_detail", args=[self.pk])

    def progress(self):
        total = self.steps.count()
        if not total:
            return 0
        return round(100 * self.steps.filter(done=True).count() / total)

    def can_view(self, user):
        if self.visibility == self.Visibility.PUBLIC or self.owner == user:
            return True
        if self.visibility == self.Visibility.FRIENDS and user.is_authenticated:
            return are_friends(self.owner, user)
        return False


class PlanStep(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="steps")
    title = models.CharField(max_length=150)
    notes = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    done = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["done", "due_date", "created"]

    def __str__(self):
        return self.title


class Post(models.Model):
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="posts")
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.IDEA)
    body = models.TextField(max_length=3000, blank=True)
    media = models.FileField(upload_to="posts/%Y/%m/", blank=True)
    media_type = models.CharField(max_length=10, blank=True)  # "image" or "video"
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="posts")
    likes = models.ManyToManyField(User, related_name="liked_posts", blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.author}: {self.body[:40]}"


@receiver(models.signals.post_delete, sender=Post)
def delete_post_media(sender, instance, **kwargs):
    if instance.media:
        instance.media.delete(save=False)


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="comments")
    body = models.TextField(max_length=1000)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]


class Friendship(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"

    from_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_requests_sent")
    to_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_requests_received")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["from_user", "to_user"], name="unique_friend_request"),
        ]


def friendship_between(a, b):
    return Friendship.objects.filter(
        Q(from_user=a, to_user=b) | Q(from_user=b, to_user=a)
    ).first()


def are_friends(a, b):
    f = friendship_between(a, b)
    return bool(f and f.status == Friendship.Status.ACCEPTED)


def friend_ids(user):
    rows = Friendship.objects.filter(
        Q(from_user=user) | Q(to_user=user), status=Friendship.Status.ACCEPTED
    ).values_list("from_user_id", "to_user_id")
    return {b if a == user.id else a for a, b in rows}


# ---------- live video ----------

class LiveStream(models.Model):
    host = models.ForeignKey(User, on_delete=models.CASCADE, related_name="streams")
    title = models.CharField(max_length=120)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.IDEA)
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="streams")
    started = models.DateTimeField(auto_now_add=True)
    ended = models.DateTimeField(null=True, blank=True)
    host_seen = models.DateTimeField(auto_now_add=True)  # last time the host's page checked in

    class Meta:
        ordering = ["-started"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("live_watch", args=[self.pk])

    @property
    def is_live(self):
        from django.utils import timezone
        return self.ended is None and (timezone.now() - self.host_seen).total_seconds() < 30


class LiveViewer(models.Model):
    """One browser tab watching a stream. `key` identifies it in signaling."""
    stream = models.ForeignKey(LiveStream, on_delete=models.CASCADE, related_name="viewers")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.CharField(max_length=32, unique=True)
    joined = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now_add=True)


class LiveSignal(models.Model):
    """WebRTC handshake messages (offer / answer / ice / hello / bye) between host and a viewer."""
    stream = models.ForeignKey(LiveStream, on_delete=models.CASCADE, related_name="signals")
    viewer = models.ForeignKey(LiveViewer, on_delete=models.CASCADE, related_name="signals")
    to_host = models.BooleanField()
    kind = models.CharField(max_length=10)
    payload = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class LiveComment(models.Model):
    stream = models.ForeignKey(LiveStream, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.CASCADE)
    body = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


# ---------- messenger ----------

class Conversation(models.Model):
    title = models.CharField(max_length=80, blank=True)   # only used for groups
    is_group = models.BooleanField(default=False)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now_add=True)       # bumped on every new message

    class Meta:
        ordering = ["-updated"]

    def get_absolute_url(self):
        return reverse("conversation", args=[self.pk])

    def other_members(self, user):
        return [m.user for m in self.memberships.all() if m.user_id != user.id]

    def name_for(self, user):
        if self.is_group:
            return self.title or ", ".join(u.username for u in self.other_members(user)[:3]) or "Group"
        others = self.other_members(user)
        return others[0].username if others else "Just you"


class Membership(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    last_read = models.DateTimeField(auto_now_add=True)
    last_delivered = models.DateTimeField(null=True, blank=True)  # newest time this member's app fetched the chat
    typing_until = models.DateTimeField(null=True, blank=True)    # "is typing…" shows until this time
    joined = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conversation", "user"], name="unique_membership")]


class Message(models.Model):
    class Kind(models.TextChoices):
        TEXT = "text", "Text"
        SYSTEM = "system", "System"
        MEETING = "meeting", "Meeting invite"
        PROJECT = "project", "Shared project"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="messages_sent")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TEXT)
    body = models.TextField(max_length=4000, blank=True)
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    meeting = models.ForeignKey("Meeting", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    edited = models.DateTimeField(null=True, blank=True)
    unsent = models.BooleanField(default=False)
    hidden_for = models.ManyToManyField(User, blank=True, related_name="+")   # "Delete for you"
    changed = models.DateTimeField(null=True, blank=True, db_index=True)  # last edit/unsend, so open chats refresh it

    EDIT_WINDOW_MINUTES = 15

    class Meta:
        ordering = ["id"]

    @property
    def in_edit_window(self):
        from django.utils import timezone
        return (self.kind == self.Kind.TEXT and not self.unsent
                and (timezone.now() - self.created).total_seconds() < self.EDIT_WINDOW_MINUTES * 60)

    def can_edit(self, user):
        from django.utils import timezone
        return (self.sender_id == user.id and self.kind == self.Kind.TEXT and not self.unsent
                and (timezone.now() - self.created).total_seconds() < self.EDIT_WINDOW_MINUTES * 60)


# ---------- video meetings ----------

class Meeting(models.Model):
    code = models.CharField(max_length=16, unique=True)    # used in the share link: /meet/<code>/
    title = models.CharField(max_length=100, blank=True)
    host = models.ForeignKey(User, on_delete=models.CASCADE, related_name="meetings_hosted")
    conversation = models.ForeignKey(Conversation, on_delete=models.SET_NULL, null=True, blank=True, related_name="meetings")
    created = models.DateTimeField(auto_now_add=True)
    ended = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.title or self.code

    def get_absolute_url(self):
        return reverse("meet_room", args=[self.code])


class MeetingPeer(models.Model):
    """One browser tab in a meeting."""
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="peers")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.CharField(max_length=32, unique=True)
    joined = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now_add=True)
    left = models.BooleanField(default=False)
    mic = models.BooleanField(default=True)
    cam = models.BooleanField(default=True)
    sharing = models.BooleanField(default=False)
    hand = models.BooleanField(default=False)


class MeetingSignal(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="signals")
    sender = models.ForeignKey(MeetingPeer, on_delete=models.CASCADE, related_name="+")
    receiver = models.ForeignKey(MeetingPeer, on_delete=models.CASCADE, related_name="inbox")
    kind = models.CharField(max_length=10)
    payload = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class MeetingChat(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="chat")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    body = models.CharField(max_length=500)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


# ---------- settings & blocking ----------

class UserSettings(models.Model):
    class Audience(models.TextChoices):
        EVERYONE = "everyone", "Everyone"
        FRIENDS = "friends", "Friends only"
        NOBODY = "nobody", "No one"

    class MeetingAccess(models.TextChoices):
        LINK = "link", "Anyone with the link"
        FRIENDS = "friends", "Only my friends and chat members"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="settings")

    # privacy
    default_project_visibility = models.CharField(max_length=20, choices=Project.Visibility.choices,
                                                  default=Project.Visibility.PRIVATE)
    who_can_message = models.CharField(max_length=10, choices=Audience.choices, default=Audience.EVERYONE)
    who_can_friend = models.CharField(max_length=10, choices=Audience.choices[:1] + [("nobody", "No one")],
                                      default=Audience.EVERYONE)
    show_friend_list = models.BooleanField(default=True)
    show_in_suggestions = models.BooleanField(default=True)

    # notifications
    notify_comments = models.BooleanField(default=True)
    notify_inspires = models.BooleanField(default=True)
    notify_friend_requests = models.BooleanField(default=True)
    notify_live = models.BooleanField(default=True)
    notify_messages = models.BooleanField(default=True)

    # meetings & video
    meet_join_muted = models.BooleanField(default=False)
    meet_join_camera_off = models.BooleanField(default=False)
    meet_mirror_video = models.BooleanField(default=True)
    meet_hd_video = models.BooleanField(default=True)
    meet_noise_suppression = models.BooleanField(default=True)
    meet_show_names = models.BooleanField(default=True)
    meet_join_sound = models.BooleanField(default=True)
    meet_access = models.CharField(max_length=10, choices=MeetingAccess.choices, default=MeetingAccess.LINK)

    # messages
    read_receipts = models.BooleanField(default=True)
    show_active_status = models.BooleanField(default=True)

    # appearance
    class Theme(models.TextChoices):
        SYSTEM = "system", "Use system setting"
        DARK = "dark", "Dark"
        LIGHT = "light", "Light"

    theme = models.CharField(max_length=10, choices=Theme.choices, default=Theme.DARK)
    accent = models.CharField(max_length=10, default="violet")
    text_size = models.CharField(max_length=6, default="normal")
    reduce_motion = models.BooleanField(default=False)

    def __str__(self):
        return f"Settings of {self.user}"


def settings_for(user):
    s, _ = UserSettings.objects.get_or_create(user=user)
    return s


class Block(models.Model):
    blocker = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blocks_made")
    blocked = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blocks_received")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["blocker", "blocked"], name="unique_block")]


def blocked_ids(user):
    """Everyone this user blocked or was blocked by: they shouldn't see each other."""
    if not user.is_authenticated:
        return set()
    rows = Block.objects.filter(Q(blocker=user) | Q(blocked=user)).values_list("blocker_id", "blocked_id")
    return {b if a == user.id else a for a, b in rows}


def is_blocked(a, b):
    return Block.objects.filter(Q(blocker=a, blocked=b) | Q(blocker=b, blocked=a)).exists()


def can_message(sender, recipient):
    """Respect blocks and the recipient's "who can message you" setting."""
    if is_blocked(sender, recipient):
        return False
    rule = settings_for(recipient).who_can_message
    if rule == UserSettings.Audience.NOBODY:
        return False
    if rule == UserSettings.Audience.FRIENDS:
        return are_friends(sender, recipient)
    return True


# ---------- admin activity log ----------

class ActivityLog(models.Model):
    """Everything that happens on Artibook, for the admin panel. Message text is never stored here."""

    class Kind(models.TextChoices):
        SIGNUP = "signup", "New account"
        LOGIN = "login", "Logged in"
        LOGOUT = "logout", "Logged out"
        POST = "post", "New post"
        POST_DELETE = "post_delete", "Post deleted"
        COMMENT = "comment", "Comment"
        PROJECT = "project", "New project"
        PROJECT_EDIT = "project_edit", "Project updated"
        PROJECT_DELETE = "project_delete", "Project deleted"
        STEP_DONE = "step_done", "Plan step completed"
        FRIEND_REQUEST = "friend_request", "Friend request"
        FRIEND_ACCEPT = "friend_accept", "New friends"
        MESSAGE = "message", "Message sent"
        MESSAGE_EDIT = "message_edit", "Message edited"
        MESSAGE_UNSEND = "message_unsend", "Message unsent"
        LIVE = "live", "Went live"
        MEETING = "meeting", "Meeting started"
        BLOCK = "block", "User blocked"
        SETTINGS = "settings", "Settings changed"
        ACCOUNT_DELETE = "account_delete", "Account deleted"
        ADMIN = "admin", "Admin action"

    kind = models.CharField(max_length=20, choices=Kind.choices, db_index=True)
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    actor_name = models.CharField(max_length=150, blank=True)     # kept even after the user is deleted
    summary = models.CharField(max_length=255)
    link = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.actor_name}: {self.summary}"


def log_activity(kind, actor=None, summary="", link=""):
    try:
        return ActivityLog.objects.create(kind=kind, actor=actor if actor and actor.pk else None,
                                          actor_name=getattr(actor, "username", "") or "", summary=summary[:255], link=link[:200])
    except Exception:      # logging must never break the real action
        return None


# ---------- protect admin accounts ----------

class ProtectedAccount(Exception):
    pass


def last_superuser(user):
    from django.contrib.auth import get_user_model
    return user.is_superuser and not get_user_model().objects.filter(is_superuser=True, is_active=True).exclude(pk=user.pk).exists()


@receiver(models.signals.pre_delete, sender=settings.AUTH_USER_MODEL)
def never_delete_last_superuser(sender, instance, **kwargs):
    """Whatever page or command tries it, the last superuser can't be deleted (so nobody gets locked out)."""
    if last_superuser(instance):
        raise ProtectedAccount(f"“{instance.username}” is the last superuser and can't be deleted. "
                               "Create another superuser first.")


def app_users():
    """Accounts that are part of the app (administrator accounts are kept separate)."""
    from django.contrib.auth import get_user_model
    return get_user_model().objects.filter(is_staff=False)


# ---------- GitHub (public data, cached so we don't hit GitHub's rate limit) ----------

class GitHubCache(models.Model):
    key = models.CharField(max_length=200, unique=True)      # e.g. "user:octocat" or "repo:octocat/hello"
    data = models.JSONField(null=True, blank=True)
    status = models.PositiveSmallIntegerField(default=200)   # 200 ok, 404 not found, 403 rate-limited...
    fetched = models.DateTimeField(auto_now=True)
