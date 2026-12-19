"""Fill the activity log with what happened before the log existed (keeps the original dates)."""
from django.db import migrations


def backfill(apps, schema_editor):
    A = apps.get_model("core", "ActivityLog")
    if A.objects.exists():
        return
    User = apps.get_model("auth", "User")
    rows = []

    def add(kind, user, summary, when, link=""):
        rows.append((when, A(kind=kind, actor=user, actor_name=user.username if user else "", summary=summary[:255], link=link)))

    for u in User.objects.all():
        add("signup", u, f"{u.username} joined Artibook", u.date_joined, f"/u/{u.username}/")
    for p in apps.get_model("core", "Project").objects.select_related("owner"):
        add("project", p.owner, f"{p.owner.username} created project “{p.title}”", p.created, f"/projects/{p.pk}/")
    for p in apps.get_model("core", "Post").objects.select_related("author"):
        add("post", p.author, f"{p.author.username} shared {'a photo' if p.media_type == 'image' else 'a video' if p.media_type == 'video' else 'an idea'}", p.created, f"/feed/#post-{p.pk}")
    for c in apps.get_model("core", "Comment").objects.select_related("author", "post__author"):
        add("comment", c.author, f"{c.author.username} commented on {c.post.author.username}'s post", c.created, f"/feed/#post-{c.post_id}")
    for f in apps.get_model("core", "Friendship").objects.select_related("from_user", "to_user"):
        if f.status == "accepted":
            add("friend_accept", f.to_user, f"{f.from_user.username} and {f.to_user.username} are now friends", f.created)
        else:
            add("friend_request", f.from_user, f"{f.from_user.username} sent a friend request to {f.to_user.username}", f.created)
    for m in apps.get_model("core", "Message").objects.select_related("sender", "conversation").exclude(kind="system"):
        if m.sender:
            add("message", m.sender, f"{m.sender.username} sent a message in {'a group chat' if m.conversation.is_group else 'a private chat'}", m.created)
    for s in apps.get_model("core", "LiveStream").objects.select_related("host"):
        add("live", s.host, f"{s.host.username} went live: “{s.title}”", s.started, f"/live/{s.pk}/")
    for m in apps.get_model("core", "Meeting").objects.select_related("host"):
        add("meeting", m.host, f"{m.host.username} started a meeting ({m.code})", m.created)

    rows.sort(key=lambda r: r[0])
    for when, obj in rows:
        obj.save()
        A.objects.filter(pk=obj.pk).update(created=when)


class Migration(migrations.Migration):
    dependencies = [("core", "0011_activity_log")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
