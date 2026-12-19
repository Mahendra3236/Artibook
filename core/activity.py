"""Fill the admin activity log automatically when things happen on Artibook."""
from django.contrib.auth.models import User
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from .models import (ActivityLog as A, Block, Comment, Friendship, LiveStream, Meeting, Message, PlanStep, Post, Project,
                     log_activity)

K = A.Kind
_deleting = set()      # accounts being deleted right now: don't log their posts/projects disappearing one by one


@receiver(pre_delete, sender=User)
def on_user_deleting(sender, instance, **kw):
    _deleting.add(instance.pk)


@receiver(post_save, sender=User)
def on_user(sender, instance, created, **kw):
    if created:
        log_activity(K.SIGNUP, instance, f"{instance.username} joined Artibook", f"/u/{instance.username}/")


@receiver(post_delete, sender=User)
def on_user_deleted(sender, instance, **kw):
    _deleting.discard(instance.pk)
    log_activity(K.ACCOUNT_DELETE, None, f"Account “{instance.username}” was permanently deleted")


@receiver(user_logged_in)
def on_login(sender, request, user, **kw):
    log_activity(K.LOGIN, user, f"{user.username} logged in")


@receiver(user_logged_out)
def on_logout(sender, request, user, **kw):
    if user:
        log_activity(K.LOGOUT, user, f"{user.username} logged out")


@receiver(post_save, sender=Post)
def on_post(sender, instance, created, **kw):
    if created:
        what = {"image": "a photo", "video": "a video"}.get(instance.media_type, "an idea")
        log_activity(K.POST, instance.author, f"{instance.author.username} shared {what} in {instance.get_category_display()}",
                     f"/feed/#post-{instance.pk}")


@receiver(post_delete, sender=Post)
def on_post_deleted(sender, instance, **kw):
    author = None if instance.author_id in _deleting else User.objects.filter(pk=instance.author_id).first()
    if author:   # skip when the whole account is being deleted
        log_activity(K.POST_DELETE, author, f"{author.username} deleted a post")


@receiver(post_save, sender=Comment)
def on_comment(sender, instance, created, **kw):
    if created:
        log_activity(K.COMMENT, instance.author, f"{instance.author.username} commented on {instance.post.author.username}'s post",
                     f"/feed/#post-{instance.post_id}")


@receiver(post_save, sender=Project)
def on_project(sender, instance, created, **kw):
    if created:
        log_activity(K.PROJECT, instance.owner, f"{instance.owner.username} created project “{instance.title}”", instance.get_absolute_url())


@receiver(post_delete, sender=Project)
def on_project_deleted(sender, instance, **kw):
    owner = None if instance.owner_id in _deleting else User.objects.filter(pk=instance.owner_id).first()
    if owner:
        log_activity(K.PROJECT_DELETE, owner, f"{owner.username} deleted project “{instance.title}”")


@receiver(pre_save, sender=PlanStep)
def on_step(sender, instance, **kw):
    if instance.pk and instance.done and not PlanStep.objects.filter(pk=instance.pk, done=True).exists():
        p = instance.project
        log_activity(K.STEP_DONE, p.owner, f"{p.owner.username} completed “{instance.title}” in {p.title}", p.get_absolute_url())


@receiver(post_save, sender=Friendship)
def on_friendship(sender, instance, created, **kw):
    a, b = instance.from_user, instance.to_user
    if created and instance.status == Friendship.Status.PENDING:
        log_activity(K.FRIEND_REQUEST, a, f"{a.username} sent a friend request to {b.username}")
    elif instance.status == Friendship.Status.ACCEPTED:
        log_activity(K.FRIEND_ACCEPT, b, f"{a.username} and {b.username} are now friends")


@receiver(pre_save, sender=Message)
def on_message_change(sender, instance, **kw):
    if not instance.pk or not instance.sender_id:
        return
    old = Message.objects.filter(pk=instance.pk).values("unsent", "body").first()
    if not old:
        return
    if instance.unsent and not old["unsent"]:
        log_activity(K.MESSAGE_UNSEND, instance.sender, f"{instance.sender.username} unsent a message")
    elif instance.body != old["body"] and not instance.unsent:
        log_activity(K.MESSAGE_EDIT, instance.sender, f"{instance.sender.username} edited a message")


@receiver(post_save, sender=Message)
def on_message(sender, instance, created, **kw):
    # privacy: only that a message was sent, never what it says
    if created and instance.sender_id and instance.kind != Message.Kind.SYSTEM:
        kind = {"meeting": "started a video call in", "project": "shared a project in"}.get(instance.kind, "sent a message in")
        where = "a group chat" if instance.conversation.is_group else "a private chat"
        log_activity(K.MESSAGE, instance.sender, f"{instance.sender.username} {kind} {where}")


@receiver(post_save, sender=LiveStream)
def on_live(sender, instance, created, **kw):
    if created:
        log_activity(K.LIVE, instance.host, f"{instance.host.username} went live: “{instance.title}”", instance.get_absolute_url())


@receiver(post_save, sender=Meeting)
def on_meeting(sender, instance, created, **kw):
    if created and not instance.conversation_id:
        log_activity(K.MEETING, instance.host, f"{instance.host.username} started a meeting ({instance.code})")


@receiver(post_save, sender=Block)
def on_block(sender, instance, created, **kw):
    if created:
        log_activity(K.BLOCK, instance.blocker, f"{instance.blocker.username} blocked {instance.blocked.username}")
