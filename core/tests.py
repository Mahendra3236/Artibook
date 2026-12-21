from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Friendship, PlanStep, Post, Project


class ArtibookTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("alice", password="pw-test-123", first_name="Alice")
        self.b = User.objects.create_user("bob", password="pw-test-123")
        self.pub = Project.objects.create(owner=self.a, title="Pub", summary="s", visibility="public")
        self.friends = Project.objects.create(owner=self.a, title="Fr", summary="s", visibility="friends")
        self.priv = Project.objects.create(owner=self.a, title="Priv", summary="s", visibility="private")
        self.step = PlanStep.objects.create(project=self.priv, title="step 1")
        self.post = Post.objects.create(author=self.a, body="hello", category="idea", project=self.pub)

    def test_public_pages(self):
        for url in ["/", "/login/", "/signup/", "/explore/", "/u/alice/", f"/projects/{self.pub.pk}/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_login_required_pages_redirect(self):
        for url in ["/feed/", "/projects/", "/projects/new/", "/people/", "/me/edit/"]:
            self.assertEqual(self.client.get(url).status_code, 302, url)

    def test_logged_in_pages(self):
        self.client.force_login(self.a)
        for url in ["/feed/", "/feed/?scope=friends", "/feed/?category=business", "/projects/",
                    "/projects/new/", "/people/", "/people/?q=bo", "/explore/?q=Pub",
                    f"/projects/{self.priv.pk}/", f"/projects/{self.priv.pk}/edit/", "/u/bob/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_signup_creates_profile(self):
        r = self.client.post("/signup/", {"username": "carol", "first_name": "C", "email": "c@example.com",
                                          "password1": "Sup3r-secret-pw", "password2": "Sup3r-secret-pw"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(User.objects.get(username="carol").profile)

    def test_visibility(self):
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(f"/projects/{self.priv.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/projects/{self.friends.pk}/").status_code, 404)
        Friendship.objects.create(from_user=self.a, to_user=self.b, status="accepted")
        self.assertEqual(self.client.get(f"/projects/{self.friends.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/projects/{self.priv.pk}/").status_code, 404)

    def test_project_and_steps(self):
        self.client.force_login(self.a)
        r = self.client.post("/projects/new/", {"title": "New", "summary": "x", "category": "business",
                                                "stage": "idea", "visibility": "private"})
        p = Project.objects.get(title="New")
        self.assertRedirects(r, p.get_absolute_url())
        self.client.post(p.get_absolute_url(), {"title": "Do it"})
        step = p.steps.get()
        self.client.post(f"/steps/{step.pk}/toggle/")
        step.refresh_from_db()
        self.assertTrue(step.done)
        self.assertEqual(p.progress(), 100)

    def test_other_user_cannot_edit(self):
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(f"/projects/{self.pub.pk}/edit/").status_code, 404)
        self.assertEqual(self.client.post(f"/steps/{self.step.pk}/toggle/").status_code, 404)
        self.assertEqual(self.client.post(f"/posts/{self.post.pk}/delete/").status_code, 404)

    def test_post_like_comment(self):
        self.client.force_login(self.b)
        self.client.post("/new/", {"body": "new idea", "category": "innovation"})
        self.assertTrue(Post.objects.filter(author=self.b, body="new idea").exists())
        self.client.post(f"/posts/{self.post.pk}/like/")
        self.assertEqual(self.post.likes.count(), 1)
        self.client.post(f"/posts/{self.post.pk}/like/")
        self.assertEqual(self.post.likes.count(), 0)
        self.client.post(f"/posts/{self.post.pk}/comment/", {"body": "nice"})
        self.assertEqual(self.post.comments.count(), 1)

    def test_cannot_link_other_users_project(self):
        self.client.force_login(self.b)
        self.client.post("/new/", {"body": "sneaky", "category": "idea", "project": self.pub.pk})
        self.assertFalse(Post.objects.filter(body="sneaky").exists())

    def test_friend_flow(self):
        self.client.force_login(self.b)
        self.client.post("/u/alice/add/")
        f = Friendship.objects.get()
        self.client.post("/u/alice/add/")  # duplicate is ignored
        self.assertEqual(Friendship.objects.count(), 1)
        self.client.force_login(self.a)
        self.client.post(f"/friends/{f.pk}/accept/")
        f.refresh_from_db()
        self.assertEqual(f.status, "accepted")

    def test_open_redirect_blocked(self):
        self.client.force_login(self.b)
        r = self.client.post(f"/posts/{self.post.pk}/like/", {"next": "https://evil.example.com/"})
        self.assertFalse(r.url.startswith("http"), r.url)

    def test_logout_flow(self):
        self.assertRedirects(self.client.get("/logout/"), "/login/")
        self.client.force_login(self.a)
        r = self.client.get("/logout/")
        self.assertContains(r, "Log out of Artibook?")
        self.assertIn("_auth_user_id", self.client.session)
        r = self.client.post("/logout/")
        self.assertContains(r, "You're logged out")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_page_and_bad_password(self):
        self.assertContains(self.client.get("/login/"), "Welcome back")
        r = self.client.post("/login/", {"username": "alice", "password": "wrong"})
        self.assertContains(r, "Wrong username or password")
        r = self.client.post("/login/", {"username": "alice", "password": "pw-test-123"})
        self.assertRedirects(r, "/feed/")

    def test_signup_errors_show(self):
        r = self.client.post("/signup/", {"username": "", "password1": "1", "password2": "2"})
        self.assertContains(r, "has-error")

    def test_compose_and_notifications(self):
        self.client.force_login(self.b)
        self.assertEqual(self.client.get("/new/").status_code, 200)
        self.client.post(f"/posts/{self.post.pk}/comment/", {"body": "great idea"})
        self.client.post("/u/alice/add/")
        self.client.force_login(self.a)
        feed = self.client.get("/feed/")
        self.assertContains(feed, 'class="badge">2<')       # 1 comment + 1 friend request
        r = self.client.get("/notifications/")
        self.assertContains(r, "great idea")
        self.assertContains(r, "wants to be friends")
        self.assertContains(self.client.get("/feed/"), 'class="badge">1<')  # comment now seen

    def test_live_stream_flow(self):
        import json
        from .models import LiveStream
        # host goes live
        self.client.force_login(self.a)
        self.assertEqual(self.client.get("/live/").status_code, 200)
        r = self.client.post("/live/start/", {"title": "Building live", "category": "innovation"})
        stream = LiveStream.objects.get()
        self.assertRedirects(r, f"/live/{stream.pk}/")
        self.assertContains(self.client.get(f"/live/{stream.pk}/"), "Ready to go live?")
        api = f"/live/{stream.pk}/api/"

        # viewer joins -> host receives hello
        self.client.force_login(self.b)
        self.assertContains(self.client.get(f"/live/{stream.pk}/"), "Connecting to alice")
        key = self.client.post(api + "join/", content_type="application/json").json()["viewer"]
        self.client.force_login(self.a)
        d = self.client.get(api + "poll/").json()
        self.assertEqual([s["kind"] for s in d["signals"]], ["hello"])
        self.assertTrue(d["live"])

        # host sends offer to viewer; viewer answers
        self.client.post(api + "signal/", json.dumps({"viewer": key, "kind": "offer", "payload": {"type": "offer", "sdp": "x"}}),
                         content_type="application/json")
        self.client.force_login(self.b)
        d = self.client.get(api + f"poll/?viewer={key}").json()
        self.assertEqual(d["signals"][0]["kind"], "offer")
        self.assertEqual(d["watching"], 1)
        self.client.post(api + "signal/", json.dumps({"viewer": key, "kind": "answer", "payload": {"type": "answer", "sdp": "y"}}),
                         content_type="application/json")
        self.client.post(api + "chat/", json.dumps({"body": "hello!"}), content_type="application/json")

        # a third user cannot read or spoof that viewer's signals
        c = User.objects.create_user("carl", password="pw-test-123")
        self.client.force_login(c)
        self.assertEqual(self.client.get(api + f"poll/?viewer={key}").json()["signals"], [])
        r = self.client.post(api + "signal/", json.dumps({"viewer": key, "kind": "answer", "payload": {}}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.post(f"/live/{stream.pk}/end/").status_code, 404)

        # host sees answer + chat, then ends the live
        self.client.force_login(self.a)
        d = self.client.get(api + "poll/?after=1").json()
        self.assertIn("answer", [s["kind"] for s in d["signals"]])
        self.assertEqual(d["chat"][0]["body"], "hello!")
        self.client.post(f"/live/{stream.pk}/end/")
        stream.refresh_from_db()
        self.assertIsNotNone(stream.ended)
        self.assertTrue(self.client.get(api + "poll/").json()["ended"])

    def test_live_shows_in_feed_and_notifications(self):
        from .models import LiveStream
        LiveStream.objects.create(host=self.a, title="Live demo")
        Friendship.objects.create(from_user=self.a, to_user=self.b, status="accepted")
        self.client.force_login(self.b)
        self.assertContains(self.client.get("/feed/"), "ring-live")
        self.assertContains(self.client.get("/notifications/"), "is live")
        self.assertContains(self.client.get("/live/"), "Live demo")


import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64

TMP_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class MediaPostTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.u = User.objects.create_user("mia", password="pw-test-123")
        self.client.force_login(self.u)

    def post(self, **data):
        data.setdefault("category", "design")
        return self.client.post("/new/", data)

    def test_photo_post_without_text(self):
        r = self.post(media=SimpleUploadedFile("pic.png", PNG, content_type="image/png"))
        self.assertRedirects(r, "/feed/")
        p = Post.objects.get()
        self.assertEqual((p.media_type, p.category), ("image", "design"))
        feed = self.client.get("/feed/")
        self.assertContains(feed, p.media.url)
        self.assertContains(feed, "<img")

    def test_video_post_with_caption(self):
        self.post(body="Demo day!", category="startup",
                  media=SimpleUploadedFile("clip.mp4", MP4, content_type="video/mp4"))
        p = Post.objects.get()
        self.assertEqual(p.media_type, "video")
        feed = self.client.get("/feed/")
        self.assertContains(feed, "<video")
        self.assertContains(feed, 'class="caption"')

    def test_rejects_fake_or_wrong_files(self):
        # an HTML page renamed to .png must be refused
        r = self.post(media=SimpleUploadedFile("evil.png", b"<html><script>alert(1)</script>", content_type="image/png"))
        self.assertContains(r, "Please upload a photo")
        r = self.post(media=SimpleUploadedFile("doc.pdf", b"%PDF-1.4", content_type="application/pdf"))
        self.assertContains(r, "Please upload a photo")
        self.assertFalse(Post.objects.exists())

    def test_needs_text_or_media(self):
        r = self.post(body="   ")
        self.assertContains(r, "Write something or add a photo or video")
        self.assertFalse(Post.objects.exists())

    def test_deleting_post_removes_file(self):
        import os
        self.post(media=SimpleUploadedFile("pic.png", PNG, content_type="image/png"))
        p = Post.objects.get()
        path = p.media.path
        self.assertTrue(os.path.exists(path))
        self.client.post(f"/posts/{p.pk}/delete/")
        self.assertFalse(os.path.exists(path))

    def test_all_categories_available(self):
        from .models import Category
        page = self.client.get("/new/")
        for value, label in Category.choices:
            self.assertContains(page, f'value="{value}"')
        self.assertGreaterEqual(len(Category.choices), 12)
        self.assertEqual(self.client.get("/feed/?category=green").status_code, 200)


class MessengerAndMeetTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("ana", password="pw-test-123")
        self.b = User.objects.create_user("ben", password="pw-test-123")
        self.c = User.objects.create_user("cai", password="pw-test-123")

    def fetch_post(self, url, data):
        return self.client.post(url, data, HTTP_X_REQUESTED_WITH="fetch")

    def test_direct_message_and_unread(self):
        from .models import Conversation
        self.client.force_login(self.a)
        r = self.client.get("/messages/with/ben/")
        conv = Conversation.objects.get()
        self.assertRedirects(r, f"/messages/{conv.pk}/")
        self.assertRedirects(self.client.get("/messages/with/ben/"), f"/messages/{conv.pk}/")  # same chat reused
        d = self.fetch_post(f"/messages/{conv.pk}/send/", {"body": "Hi Ben, idea for you!"}).json()
        self.assertIn("Hi Ben, idea for you!", d["html"])

        self.client.force_login(self.b)
        self.assertEqual(self.client.get("/messages/unread/").json()["unread"], 1)
        page = self.client.get(f"/messages/{conv.pk}/")
        self.assertContains(page, "Hi Ben, idea for you!")
        self.assertEqual(self.client.get("/messages/unread/").json()["unread"], 0)
        d = self.client.get(f"/messages/{conv.pk}/poll/?after=0").json()
        self.assertIn("idea for you", d["html"])

    def test_outsider_cannot_read_or_send(self):
        from .models import Conversation
        self.client.force_login(self.a)
        self.client.get("/messages/with/ben/")
        conv = Conversation.objects.get()
        self.fetch_post(f"/messages/{conv.pk}/send/", {"body": "secret"})
        self.client.force_login(self.c)
        self.assertEqual(self.client.get(f"/messages/{conv.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/messages/{conv.pk}/poll/").status_code, 404)
        self.assertEqual(self.client.post(f"/messages/{conv.pk}/send/", {"body": "x"}).status_code, 404)
        self.assertEqual(self.client.post(f"/messages/{conv.pk}/call/").status_code, 404)

    def test_group_chat_and_project_share(self):
        from .models import Conversation, Message
        self.client.force_login(self.a)
        r = self.client.post("/messages/new/", {"members": ["ben", "cai"], "title": "Founders"})
        conv = Conversation.objects.get()
        self.assertTrue(conv.is_group)
        self.assertEqual(conv.memberships.count(), 3)
        proj = Project.objects.create(owner=self.a, title="SolarPack", summary="s", visibility="public")
        priv = Project.objects.create(owner=self.c, title="Hidden", summary="s", visibility="private")
        self.fetch_post(f"/messages/{conv.pk}/send/", {"project": proj.pk})
        self.assertEqual(Message.objects.filter(kind="project").count(), 1)
        # can't share a project you can't see
        self.assertEqual(self.fetch_post(f"/messages/{conv.pk}/send/", {"project": priv.pk}).status_code, 400)
        self.client.post(f"/messages/{conv.pk}/rename/", {"title": "Solar team"})
        conv.refresh_from_db()
        self.assertEqual(conv.title, "Solar team")
        self.client.force_login(self.c)
        self.assertContains(self.client.get(f"/messages/{conv.pk}/"), "SolarPack")
        self.client.post(f"/messages/{conv.pk}/leave/")
        self.assertEqual(conv.memberships.count(), 2)

    def test_call_from_chat_and_meeting_flow(self):
        import json
        from .models import Conversation, Meeting, Message
        self.client.force_login(self.a)
        self.client.get("/messages/with/ben/")
        conv = Conversation.objects.get()
        r = self.client.post(f"/messages/{conv.pk}/call/")
        meeting = Meeting.objects.get()
        self.assertRedirects(r, f"/meet/{meeting.code}/")
        self.assertTrue(Message.objects.filter(kind="meeting", meeting=meeting).exists())
        self.assertContains(self.client.get(f"/meet/{meeting.code}/"), "Join now")
        api = f"/meet/{meeting.code}/api/"
        ja = self.client.post(api + "join/", "{}", content_type="application/json").json()
        self.assertEqual(ja["peers"], [])

        # ben joins with the link and is told to call ana
        self.client.force_login(self.b)
        self.assertContains(self.client.get(f"/messages/{conv.pk}/"), "Join")
        jb = self.client.post(api + "join/", "{}", content_type="application/json").json()
        self.assertEqual(jb["peers"], [ja["peer"]])
        self.client.post(api + "signal/", json.dumps({"from": jb["peer"], "to": ja["peer"], "kind": "offer",
                                                      "payload": {"type": "offer", "sdp": "x"}}), content_type="application/json")
        self.client.post(api + "chat/", json.dumps({"body": "hello team"}), content_type="application/json")

        # cai can't pretend to be ben
        self.client.force_login(self.c)
        r = self.client.post(api + "signal/", json.dumps({"from": jb["peer"], "to": ja["peer"], "kind": "offer", "payload": {}}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get(api + f"poll/?peer={ja['peer']}").status_code, 404)
        self.assertEqual(self.client.post(f"/meet/{meeting.code}/end/").status_code, 404)

        # ana receives the offer, sees ben and the chat, then ends the meeting
        self.client.force_login(self.a)
        d = self.client.get(api + f"poll/?peer={ja['peer']}&mic=1&cam=0").json()
        self.assertEqual(d["signals"][0]["kind"], "offer")
        self.assertEqual([p["name"] for p in d["peers"]], ["ben"])
        self.assertEqual(d["chat"][0]["body"], "hello team")
        self.client.post(f"/meet/{meeting.code}/end/")
        self.assertTrue(self.client.get(api + f"poll/?peer={ja['peer']}").json()["ended"])

    def test_meet_home_new_and_join_by_link(self):
        from .models import Meeting
        self.client.force_login(self.a)
        r = self.client.post("/meet/", {"action": "new", "title": "Pitch practice"})
        m = Meeting.objects.get()
        self.assertRedirects(r, f"/meet/{m.code}/")
        self.client.force_login(self.b)
        r = self.client.post("/meet/", {"action": "join", "code": f"http://127.0.0.1:8000/meet/{m.code}/"})
        self.assertRedirects(r, f"/meet/{m.code}/")
        r = self.client.post("/meet/", {"action": "join", "code": "nope"})
        self.assertRedirects(r, "/meet/")
        self.assertEqual(self.client.get("/meet/").status_code, 200)


class SettingsTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("amy", password="pw-test-123", email="amy@example.com")
        self.b = User.objects.create_user("bo", password="pw-test-123")
        self.client.force_login(self.a)

    def test_every_section_loads(self):
        from .settings_views import SECTIONS
        self.assertEqual(self.client.get("/settings/").status_code, 200)
        for slug, *_ in SECTIONS:
            self.assertEqual(self.client.get(f"/settings/{slug}/").status_code, 200, slug)
        self.assertEqual(self.client.get("/settings/nope/").status_code, 404)

    def test_profile_three_dot_menu(self):
        own = self.client.get("/u/amy/")
        self.assertContains(own, "dots-menu")
        self.assertContains(own, "Settings &amp; privacy")
        other = self.client.get("/u/bo/")
        self.assertContains(other, "Block bo")

    def test_account_and_password(self):
        r = self.client.post("/settings/account/", {"first_name": "Amy", "last_name": "Lee", "username": "amy", "email": "new@example.com"})
        self.assertRedirects(r, "/settings/account/")
        self.a.refresh_from_db()
        self.assertEqual(self.a.email, "new@example.com")
        r = self.client.post("/settings/account/", {"username": "BO", "email": ""})
        self.assertContains(r, "That username is taken")
        self.client.post("/settings/password/", {"old_password": "pw-test-123", "new_password1": "N3w-strong-pass!", "new_password2": "N3w-strong-pass!"})
        self.a.refresh_from_db()
        self.assertTrue(self.a.check_password("N3w-strong-pass!"))
        self.assertEqual(self.client.get("/settings/").status_code, 200)   # still logged in

    def test_who_can_message_and_friend(self):
        from .models import Conversation, Friendship, settings_for
        s = settings_for(self.b); s.who_can_message = "nobody"; s.who_can_friend = "nobody"; s.save()
        self.client.get("/messages/with/bo/")
        self.assertFalse(Conversation.objects.exists())
        self.client.post("/u/bo/add/")
        self.assertFalse(Friendship.objects.exists())
        s.who_can_message = "friends"; s.save()
        self.client.get("/messages/with/bo/")
        self.assertFalse(Conversation.objects.exists())
        Friendship.objects.create(from_user=self.a, to_user=self.b, status="accepted")
        self.client.get("/messages/with/bo/")
        self.assertTrue(Conversation.objects.exists())

    def test_block_hides_everything(self):
        from .models import Conversation, Friendship
        Post.objects.create(author=self.b, body="bo's idea", category="idea")
        Friendship.objects.create(from_user=self.a, to_user=self.b, status="accepted")
        self.assertContains(self.client.get("/feed/"), "bo&#x27;s idea")
        self.client.post("/u/bo/block/")
        self.assertFalse(Friendship.objects.exists())          # blocking also unfriends
        self.assertNotContains(self.client.get("/feed/"), "bo&#x27;s idea")
        self.assertContains(self.client.get("/u/bo/"), "You blocked bo")
        self.assertContains(self.client.get("/settings/blocked/"), "bo")
        # bo can't reach amy either
        self.client.force_login(self.b)
        self.assertContains(self.client.get("/u/amy/"), "isn")
        self.client.get("/messages/with/amy/")
        self.assertFalse(Conversation.objects.exists())
        self.client.force_login(self.a)
        self.client.post("/u/bo/unblock/")
        self.assertContains(self.client.get("/feed/"), "bo&#x27;s idea")

    def test_default_visibility_and_notifications(self):
        from .models import Comment, settings_for
        s = settings_for(self.a); s.default_project_visibility = "public"; s.notify_comments = False; s.save()
        self.assertContains(self.client.get("/projects/new/"), 'value="public" selected')
        post = Post.objects.create(author=self.a, body="hi", category="idea")
        Comment.objects.create(post=post, author=self.b, body="nice one")
        self.assertNotContains(self.client.get("/notifications/"), "nice one")
        s.notify_comments = True; s.save()
        self.assertContains(self.client.get("/notifications/"), "nice one")

    def test_meeting_settings_and_private_meetings(self):
        from .models import Meeting, settings_for
        s = settings_for(self.a); s.meet_join_muted = True; s.meet_mirror_video = False; s.meet_access = "friends"; s.save()
        m = Meeting.objects.create(code="abc-defg-hij", host=self.a)
        page = self.client.get("/meet/abc-defg-hij/")
        self.assertContains(page, 'data-join-muted="1"')
        self.assertContains(page, "no-mirror")
        self.client.force_login(self.b)                         # not a friend: blocked by host setting
        self.assertEqual(self.client.get("/meet/abc-defg-hij/").status_code, 403)
        self.assertEqual(self.client.post("/meet/abc-defg-hij/api/join/", "{}", content_type="application/json").status_code, 403)

    def test_appearance_and_logout_others(self):
        self.client.post("/settings/appearance/", {"theme": "dark", "accent": "green", "text_size": "large", "reduce_motion": "on"})
        page = self.client.get("/feed/")
        self.assertContains(page, "accent-green")
        self.assertContains(page, "reduce-motion")
        self.assertContains(page, 'class="text-large"')
        other = self.client_class(); other.force_login(self.a); other.get("/feed/")
        self.assertContains(self.client.get("/settings/security/"), "<span>1</span>")
        self.client.post("/settings/logout-others/")
        self.assertEqual(other.get("/feed/").status_code, 302)  # the other browser was logged out
        self.assertEqual(self.client.get("/feed/").status_code, 200)

    def test_download_and_delete(self):
        import json
        Project.objects.create(owner=self.a, title="Mine", summary="s")
        d = json.loads(self.client.get("/settings/download/").content)
        self.assertEqual(d["account"]["username"], "amy")
        self.assertEqual(d["projects"][0]["title"], "Mine")
        r = self.client.post("/settings/data/", {"password": "wrong", "confirm": "on"})
        self.assertContains(r, "isn")
        self.assertTrue(User.objects.filter(username="amy").exists())
        self.client.post("/settings/data/", {"password": "pw-test-123", "confirm": "on"})
        self.assertFalse(User.objects.filter(username="amy").exists())


    def test_theme_choice(self):
        from .models import settings_for
        self.assertContains(self.client.get("/feed/"), 'data-theme-pref="dark"')         # default keeps the dark look
        self.client.post("/settings/appearance/", {"theme": "light", "accent": "violet", "text_size": "normal"})
        self.assertEqual(settings_for(self.a).theme, "light")
        self.assertContains(self.client.get("/feed/"), 'data-theme-pref="light"')
        r = self.client.post("/settings/theme/", {"theme": "system"}, HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(r.status_code, 204)
        self.assertContains(self.client.get("/u/amy/"), 'data-theme-pref="system"')
        self.assertContains(self.client.get("/u/amy/"), 'data-set-theme="system" class="on"')
        self.assertEqual(self.client.post("/settings/theme/", {"theme": "purple"}).status_code, 400)
        self.client.logout()
        self.assertContains(self.client.get("/"), 'data-theme-pref="system"')            # visitors follow their device


class ChatStatusTests(TestCase):
    def setUp(self):
        from .models import Conversation
        self.a = User.objects.create_user("ari", password="pw-test-123")
        self.b = User.objects.create_user("bea", password="pw-test-123")
        self.client.force_login(self.a)
        self.client.get("/messages/with/bea/")
        self.conv = Conversation.objects.get()
        self.base = f"/messages/{self.conv.pk}/"

    def send(self, body):
        return self.client.post(self.base + "send/", {"body": body}, HTTP_X_REQUESTED_WITH="fetch").json()["id"]

    def poll(self, **q):
        from urllib.parse import urlencode
        return self.client.get(self.base + "poll/?" + urlencode({"after": 0, **q})).json()

    def test_edit_within_window_only(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import Message
        mid = self.send("helo")
        r = self.client.post(self.base + f"m/{mid}/edit/", {"body": "hello"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Edited", r.json()["html"])
        m = Message.objects.get(pk=mid)
        self.assertEqual(m.body, "hello")
        self.assertIsNotNone(m.edited)
        Message.objects.filter(pk=mid).update(created=timezone.now() - timedelta(minutes=20))
        self.assertEqual(self.client.post(self.base + f"m/{mid}/edit/", {"body": "late"}).status_code, 400)
        # someone else can't edit or unsend it
        self.client.force_login(self.b)
        self.assertEqual(self.client.post(self.base + f"m/{mid}/edit/", {"body": "x"}).status_code, 404)
        self.assertEqual(self.client.post(self.base + f"m/{mid}/unsend/").status_code, 404)

    def test_unsend_reaches_the_other_person(self):
        from .models import Message
        mid = self.send("oops wrong chat")
        self.client.force_login(self.b)
        first = self.poll(visible=1)
        self.assertIn("oops wrong chat", first["html"])
        self.client.force_login(self.a)
        r = self.client.post(self.base + f"m/{mid}/unsend/").json()
        self.assertTrue(r["gone"])                                   # vanishes from the sender's chat
        self.assertNotContains(self.client.get(self.base), "unsent a message")
        self.assertEqual(Message.objects.get(pk=mid).body, "")
        self.client.force_login(self.b)
        d = self.poll(after=mid, since=first["now"] - 1)
        self.assertEqual(len(d["changed"]), 1)
        self.assertIn("ari unsent a message", d["changed"][0]["html"])
        self.assertNotContains(self.client.get(self.base), "oops wrong chat")

    def test_typing_bubble(self):
        self.client.post(self.base + "typing/", {"typing": "1"})
        self.client.force_login(self.b)
        self.assertTrue(self.poll()["status"][0]["typing"])
        self.client.force_login(self.a)
        self.client.post(self.base + "typing/", {"typing": "0"})
        self.client.force_login(self.b)
        self.assertFalse(self.poll()["status"][0]["typing"])

    def test_sent_delivered_seen_and_online(self):
        self.send("are you there?")
        s = self.poll()["status"][0]
        self.assertEqual(s["name"], "bea")
        delivered_before, read_before = s["delivered"], s["read"]
        self.assertIsNone(delivered_before)                      # bea hasn't opened Artibook yet
        self.assertFalse(s["online"])
        self.client.force_login(self.b)
        self.client.get("/messages/unread/")                      # bea's app fetched: delivered
        self.client.force_login(self.a)
        s = self.poll()["status"][0]
        self.assertIsNotNone(s["delivered"])
        self.assertTrue(s["online"])                              # bea was just active
        self.client.force_login(self.b)
        self.poll(visible=1)                                      # bea has the chat open: seen
        self.client.force_login(self.a)
        s2 = self.poll()["status"][0]
        self.assertGreater(s2["read"], s["delivered"] - 1)

    def test_privacy_switches_hide_seen_and_active(self):
        from .models import settings_for
        p = settings_for(self.b); p.read_receipts = False; p.show_active_status = False; p.save()
        self.client.force_login(self.b)
        self.poll(visible=1)
        self.client.force_login(self.a)
        s = self.poll()["status"][0]
        self.assertIsNone(s["read"])
        self.assertIsNone(s["online"])
        self.assertIsNotNone(s["delivered"])                      # delivered is always shown


    def test_delete_for_me_keeps_it_for_others(self):
        mid = self.send("only bea should keep this")
        first = self.poll()
        r = self.client.post(self.base + f"m/{mid}/delete/").json()
        self.assertTrue(r["gone"])
        self.assertNotContains(self.client.get(self.base), "only bea should keep this")      # gone for ari
        d = self.poll(after=mid, since=first["now"] - 1)                                   # ari's other tabs remove it
        self.assertEqual(d["changed"], [{"id": mid, "gone": True}])
        self.client.force_login(self.b)
        self.assertContains(self.client.get(self.base), "only bea should keep this")       # still there for bea
        self.assertNotIn("gone", str(self.poll(after=mid, since=first["now"] - 1)["changed"]))

    def test_delete_received_message_and_outsiders(self):
        mid = self.send("hi bea")
        self.client.force_login(self.b)
        self.client.post(self.base + f"m/{mid}/delete/")                                   # bea deletes what she got
        self.assertNotContains(self.client.get(self.base), "hi bea")
        self.client.force_login(self.a)
        self.assertContains(self.client.get(self.base), "hi bea")                          # ari still has it
        c = User.objects.create_user("cy", password="pw-test-123")
        self.client.force_login(c)
        self.assertEqual(self.client.post(self.base + f"m/{mid}/delete/").status_code, 404)

    def test_chat_list_preview_skips_hidden(self):
        self.send("first")
        mid = self.send("second")
        self.client.post(self.base + f"m/{mid}/delete/")
        page = self.client.get("/messages/").content.decode()
        self.assertIn("You: first", page)
        self.assertNotIn("You: second", page)


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class AdminPanelTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "boss@example.com", "pw-test-123")
        self.mod = User.objects.create_user("mod", password="pw-test-123", is_staff=True)
        self.joe = User.objects.create_user("joe", password="pw-test-123")

    def test_only_admins_get_in(self):
        self.assertEqual(self.client.get("/panel/").status_code, 302)          # not logged in -> login page
        self.client.force_login(self.joe)
        for url in ["/panel/", "/panel/activity/", "/panel/users/", f"/panel/users/{self.joe.pk}/", "/panel/activity/feed/"]:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(f"/panel/users/{self.mod.pk}/delete/").status_code, 403)
        self.client.force_login(self.mod)
        for url in ["/panel/", "/panel/activity/", "/panel/activity/?kind=signup&q=jo", "/panel/users/?sort=posts&q=j",
                    f"/panel/users/{self.joe.pk}/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_activity_is_recorded(self):
        from .models import ActivityLog
        self.client.force_login(self.joe)
        p = Project.objects.create(owner=self.joe, title="Rocket", summary="s")
        Post.objects.create(author=self.joe, body="hello", category="idea")
        kinds = set(ActivityLog.objects.values_list("kind", flat=True))
        self.assertTrue({"signup", "project", "post", "login"} <= kinds, kinds)
        self.client.force_login(self.mod)
        page = self.client.get("/panel/activity/")
        self.assertContains(page, "joe created project “Rocket”")
        d = self.client.get("/panel/activity/feed/?after=0").json()
        self.assertGreater(d["count"], 0)

    def test_message_text_never_logged(self):
        from .models import ActivityLog
        User.objects.create_user("pal", password="pw-test-123")
        self.client.force_login(self.joe)
        self.client.get("/messages/with/pal/")
        conv = self.joe.memberships.get().conversation
        self.client.post(f"/messages/{conv.pk}/send/", {"body": "my secret plan"})
        self.assertFalse(ActivityLog.objects.filter(summary__icontains="secret").exists())
        self.assertTrue(ActivityLog.objects.filter(kind="message", actor=self.joe).exists())

    def test_permanent_delete_needs_both_checks(self):
        import os
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.joe)
        self.client.post("/new/", {"category": "idea", "media": SimpleUploadedFile("p.png", PNG, content_type="image/png")})
        path = Post.objects.get(author=self.joe).media.path
        self.client.force_login(self.mod)
        url = f"/panel/users/{self.joe.pk}/delete/"
        self.client.post(url, {"confirm_username": "jo", "password": "pw-test-123"})        # wrong name
        self.client.post(url, {"confirm_username": "joe", "password": "nope"})              # wrong password
        self.assertTrue(User.objects.filter(username="joe").exists())
        r = self.client.post(url, {"confirm_username": "joe", "password": "pw-test-123", "reason": "spam"})
        self.assertRedirects(r, "/panel/users/")
        self.assertFalse(User.objects.filter(username="joe").exists())
        self.assertFalse(Post.objects.exists())
        self.assertFalse(os.path.exists(path))                                              # their photo file is gone too
        from .models import ActivityLog
        self.assertTrue(ActivityLog.objects.filter(kind="admin", summary__contains="removed user “joe” (spam)").exists())

    def test_admins_protected(self):
        self.client.force_login(self.mod)
        # a normal admin can't remove another admin or themselves
        self.client.post(f"/panel/users/{self.boss.pk}/delete/", {"confirm_username": "boss", "password": "pw-test-123"})
        self.client.post(f"/panel/users/{self.mod.pk}/delete/", {"confirm_username": "mod", "password": "pw-test-123"})
        self.assertEqual(User.objects.filter(username__in=["boss", "mod"]).count(), 2)
        self.client.post(f"/panel/users/{self.joe.pk}/staff/")                              # only superusers grant admin
        self.joe.refresh_from_db(); self.assertFalse(self.joe.is_staff)
        self.client.force_login(self.boss)
        self.client.post(f"/panel/users/{self.joe.pk}/staff/")
        self.joe.refresh_from_db(); self.assertTrue(self.joe.is_staff)

    def test_deactivate_and_moderate_post(self):
        post = Post.objects.create(author=self.joe, body="bad post", category="idea")
        self.client.force_login(self.mod)
        self.client.post(f"/panel/users/{self.joe.pk}/active/")
        self.joe.refresh_from_db(); self.assertFalse(self.joe.is_active)
        self.client.post(f"/panel/posts/{post.pk}/delete/")
        self.assertFalse(Post.objects.exists())

    def test_django_admin_restyled(self):
        self.client.force_login(self.boss)
        page = self.client.get("/admin/")
        self.assertContains(page, "core/admin.css")
        self.assertContains(page, "Admin panel")


class AdminSeparationTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "root@example.com", "pw-test-123")
        self.ann = User.objects.create_user("ann", password="pw-test-123")

    def test_admin_login_lands_in_panel(self):
        r = self.client.post("/login/", {"username": "root", "password": "pw-test-123"})
        self.assertRedirects(r, "/panel/")
        r = self.client.post("/logout/")
        r = self.client.post("/login/", {"username": "ann", "password": "pw-test-123"})
        self.assertRedirects(r, "/feed/")

    def test_admin_kept_out_of_app_features(self):
        self.client.force_login(self.root)
        for url in ["/", "/feed/", "/new/", "/messages/", "/projects/", "/settings/", "/notifications/", "/people/", "/live/start/"]:
            self.assertRedirects(self.client.get(url), "/panel/", fetch_redirect_response=False, msg_prefix=url)
        self.assertRedirects(self.client.get("/u/root/"), "/panel/me/")
        self.assertEqual(self.client.get("/u/ann/").status_code, 200)              # admins may look at a user's profile
        self.assertContains(self.client.get("/u/ann/"), "Manage in admin panel")

    def test_admins_invisible_to_users(self):
        self.client.force_login(self.ann)
        self.assertEqual(self.client.get("/u/root/").status_code, 404)
        self.assertNotContains(self.client.get("/people/?q=ro"), "@root")
        self.assertNotContains(self.client.get("/messages/new/"), 'value="root"')
        self.assertEqual(self.client.get("/messages/with/root/").status_code, 404)
        self.assertEqual(self.client.post("/u/root/add/").status_code, 404)
        self.client.force_login(self.root)
        page = self.client.get("/panel/users/")
        self.assertContains(page, "ann")
        self.assertNotContains(page, f'data-href="/panel/users/{self.root.pk}/"')
        self.assertContains(page, "1 account on Artibook")                         # app users only

    def test_admin_profile_and_new_admin(self):
        self.client.force_login(self.root)
        self.assertContains(self.client.get("/panel/me/"), "Superuser")
        self.client.post("/panel/me/", {"form": "profile", "first_name": "Rita", "last_name": "", "email": "r@example.com"})
        self.root.refresh_from_db(); self.assertEqual(self.root.first_name, "Rita")
        self.client.post("/panel/admins/", {"username": "helper", "email": "", "password": "Str0ng-pass-99"})
        helper = User.objects.get(username="helper")
        self.assertTrue(helper.is_staff and not helper.is_superuser)
        self.client.force_login(helper)                                              # plain admins can't add admins
        self.client.post("/panel/admins/", {"username": "x2", "password": "Str0ng-pass-99"})
        self.assertFalse(User.objects.filter(username="x2").exists())

    def test_last_superuser_cannot_be_deleted(self):
        from .models import ProtectedAccount
        from django.db import transaction
        with self.assertRaises(ProtectedAccount), transaction.atomic():
            self.root.delete()
        self.assertTrue(User.objects.filter(username="root").exists())
        self.client.force_login(self.root)
        # the built-in admin hides the delete option for yourself
        r = self.client.get(f"/admin/auth/user/{self.root.pk}/delete/")
        self.assertIn(r.status_code, (302, 403))
        self.client.post("/admin/auth/user/", {"action": "delete_selected", "_selected_action": [self.root.pk], "post": "yes"})
        self.assertTrue(User.objects.filter(username="root").exists())
        # a second superuser makes deleting the first one possible again
        User.objects.create_superuser("root2", "", "pw-test-123")
        self.root.delete()
        self.assertFalse(User.objects.filter(username="root").exists())


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class ProfilePhotoLinkTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("lia", password="pw-test-123")
        self.client.force_login(self.u)

    def save(self, **extra):
        data = {"headline": "Maker", "bio": "", "location": "", "website": "",
                "linkedin": "", "github": "", "x_twitter": "", "instagram": "", "facebook": "", "youtube": "",
                "links-TOTAL_FORMS": "1", "links-INITIAL_FORMS": "0", "links-MIN_NUM_FORMS": "0", "links-MAX_NUM_FORMS": "5",
                "links-0-label": "", "links-0-url": ""}
        data.update(extra)
        return self.client.post("/settings/profile/", data)

    def test_photo_upload_replace_remove(self):
        import os
        r = self.save(photo=SimpleUploadedFile("me.png", PNG, content_type="image/png"))
        self.assertRedirects(r, "/settings/profile/")
        self.u.profile.refresh_from_db()
        first = self.u.profile.photo.path
        self.assertTrue(os.path.exists(first))
        self.assertContains(self.client.get("/u/lia/"), "data-photo")
        self.save(photo=SimpleUploadedFile("me2.png", PNG, content_type="image/png"))      # replace
        self.u.profile.refresh_from_db()
        self.assertFalse(os.path.exists(first))                                            # old file cleaned up
        second = self.u.profile.photo.path
        self.save(remove_photo="on")                                                       # remove
        self.u.profile.refresh_from_db()
        self.assertFalse(self.u.profile.photo)
        self.assertFalse(os.path.exists(second))

    def test_rejects_fake_photo(self):
        r = self.save(photo=SimpleUploadedFile("x.png", b"<script>alert(1)</script>", content_type="image/png"))
        self.assertContains(r, "Please choose a photo")
        r = self.save(photo=SimpleUploadedFile("clip.mp4", MP4, content_type="video/mp4"))
        self.assertContains(r, "Please choose a photo")

    def test_social_usernames_become_links(self):
        self.save(github="@lia-codes", x_twitter="lia", linkedin="linkedin.com/in/lia", website="lia.dev")
        p = self.u.profile; p.refresh_from_db()
        self.assertEqual(p.github, "https://github.com/lia-codes")
        self.assertEqual(p.x_twitter, "https://x.com/lia")
        self.assertEqual(p.linkedin, "https://linkedin.com/in/lia")
        self.assertEqual(p.website, "https://lia.dev")
        page = self.client.get("/u/lia/")
        self.assertContains(page, 'href="https://github.com/lia-codes"')
        self.assertContains(page, 'rel="noopener nofollow ugc"')
        r = self.save(github="javascript:alert(1)")
        self.assertContains(r, "valid link")

    def test_other_links_add_and_remove(self):
        from .models import ProfileLink
        self.save(**{"links-0-label": "Portfolio", "links-0-url": "lia.design"})
        link = ProfileLink.objects.get()
        self.assertEqual(link.url, "https://lia.design")
        self.assertContains(self.client.get("/u/lia/"), "Portfolio")
        self.save(**{"links-TOTAL_FORMS": "1", "links-INITIAL_FORMS": "1", "links-0-id": str(link.pk),
                     "links-0-label": "Portfolio", "links-0-url": "https://lia.design", "links-0-DELETE": "on"})
        self.assertFalse(ProfileLink.objects.exists())
        # at most 5
        extra = {"links-TOTAL_FORMS": "6", "links-INITIAL_FORMS": "0"}
        for i in range(6):
            extra[f"links-{i}-label"] = f"L{i}"; extra[f"links-{i}-url"] = f"https://e{i}.com"
        self.save(**extra)
        self.assertFalse(ProfileLink.objects.exists())

    def test_photo_shows_in_feed_and_chat_and_is_deleted_with_account(self):
        import os
        self.save(photo=SimpleUploadedFile("me.png", PNG, content_type="image/png"))
        self.u.profile.refresh_from_db()
        path = self.u.profile.photo.path
        Post.objects.create(author=self.u, body="hi", category="idea")
        self.assertContains(self.client.get("/feed/"), "data-photo")
        self.u.delete()
        self.assertFalse(os.path.exists(path))


class GitHubTests(TestCase):
    USER = {"login": "lia-codes", "name": "Lia", "avatar_url": "https://avatars.githubusercontent.com/u/1?v=4",
            "bio": "I build things", "followers": 1234, "following": 5, "public_repos": 2}
    REPOS = [{"name": "rocket", "description": "A tiny rocket", "language": "Python", "stargazers_count": 42,
              "forks_count": 3, "fork": False, "pushed_at": "2026-12-01T10:00:00Z", "html_url": "https://github.com/lia-codes/rocket"},
             {"name": "forked", "description": "", "language": "Go", "stargazers_count": 0, "forks_count": 0,
              "fork": True, "pushed_at": "2026-11-01T10:00:00Z", "html_url": "https://github.com/lia-codes/forked"}]
    REPO = {"name": "rocket", "owner": {"login": "lia-codes"}, "description": "A tiny rocket", "stargazers_count": 42,
            "forks_count": 3, "watchers_count": 42, "html_url": "https://github.com/lia-codes/rocket", "default_branch": "main",
            "topics": ["space"], "pushed_at": "2026-12-01T10:00:00Z", "license": {"spdx_id": "MIT"}}
    README = ('<h1>Rocket</h1><p>Hello <a href="docs/guide.md">guide</a> <a href="javascript:alert(1)">bad</a></p>'
              '<img src="img/shot.png" onerror="alert(1)"><script>alert("x")</script><iframe src="https://evil"></iframe>')

    def setUp(self):
        from unittest.mock import patch
        self.calls = []

        def fake(path, accept="application/vnd.github+json"):
            self.calls.append(path)
            if path.startswith("/users/lia-codes/repos"):
                return 200, self.REPOS
            if path == "/users/lia-codes":
                return 200, self.USER
            if path == "/repos/lia-codes/rocket":
                return 200, self.REPO
            if path.endswith("/languages"):
                return 200, {"Python": 900, "HTML": 100}
            if "/commits" in path:
                return 200, [{"sha": "abc1234567", "html_url": "https://github.com/x", "commit": {"message": "Launch!\n\nmore", "author": {"date": "2026-12-01T10:00:00Z"}}}]
            if path.endswith("/readme"):
                return 200, self.README
            return 404, None
        p = patch("core.github._get", side_effect=fake)
        p.start()
        self.addCleanup(p.stop)
        self.lia = User.objects.create_user("lia", password="pw-test-123")
        self.lia.profile.github = "https://github.com/lia-codes"
        self.lia.profile.save()
        self.viewer = User.objects.create_user("vic", password="pw-test-123")
        self.client.force_login(self.viewer)

    def test_profile_section_and_card(self):
        self.assertContains(self.client.get("/u/lia/"), 'id="gh-section"')
        html = self.client.get("/u/lia/github/card/").json()["html"]
        self.assertIn("1.2k", html)              # followers, shortened
        self.assertIn("rocket", html)
        self.assertNotIn("forked", html)         # the card shows the person's own work, not forks
        # cached: a second view doesn't call GitHub again
        n = len(self.calls)
        self.client.get("/u/lia/github/card/")
        self.assertEqual(len(self.calls), n)

    def test_uses_last_copy_when_github_limits_us(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        from .models import GitHubCache
        self.client.get("/u/lia/github/card/")
        GitHubCache.objects.update(fetched=timezone.now() - timedelta(days=1))    # make the cache stale
        with patch("core.github._get", return_value=(403, None)):
            html = self.client.get("/u/lia/github/card/").json()["html"]
        self.assertIn("rocket", html)

    def test_repos_and_repo_pages(self):
        page = self.client.get("/u/lia/github/")
        self.assertContains(page, "rocket")
        self.assertContains(page, "forked")      # the full list can show forks
        r = self.client.get("/u/lia/github/rocket/")
        self.assertContains(r, "A tiny rocket")
        self.assertContains(r, "Launch!")
        self.assertContains(r, "MIT")
        self.assertContains(r, 'href="https://github.com/lia-codes/rocket/blob/main/docs/guide.md"')
        self.assertContains(r, 'src="https://raw.githubusercontent.com/lia-codes/rocket/main/img/shot.png"')
        body = r.content.decode()
        self.assertNotIn("javascript:alert", body)
        self.assertNotIn("onerror", body)
        self.assertNotIn('alert("x")', body)
        self.assertNotIn("evil", body)
        self.assertEqual(self.client.get("/u/lia/github/nope/").status_code, 404)
        self.assertEqual(self.client.get("/u/lia/github/..%2F..%2Fetc/").status_code, 404)

    def test_privacy(self):
        from .models import Block
        self.lia.profile.show_github = False
        self.lia.profile.save()
        self.assertNotContains(self.client.get("/u/lia/"), 'id="gh-section"')
        self.assertEqual(self.client.get("/u/lia/github/").status_code, 404)
        self.lia.profile.show_github = True
        self.lia.profile.save()
        Block.objects.create(blocker=self.lia, blocked=self.viewer)
        self.assertEqual(self.client.get("/u/lia/github/").status_code, 404)

    def test_no_github_link(self):
        self.assertEqual(self.client.get("/u/vic/github/").status_code, 404)
        self.assertNotContains(self.client.get("/u/vic/"), 'id="gh-section"')


class InstallableAppTests(TestCase):
    def test_manifest_is_installable(self):
        from django.contrib.staticfiles import finders
        r = self.client.get("/manifest.webmanifest")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/manifest+json")
        m = r.json()
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["start_url"], "/?source=app")
        sizes = {i["sizes"] for i in m["icons"]}
        self.assertTrue({"192x192", "512x512"} <= sizes)                 # what Chrome needs to offer "Install"
        self.assertTrue(any(i.get("purpose") == "maskable" for i in m["icons"]))
        self.assertEqual({sc["form_factor"] for sc in m["screenshots"]}, {"narrow", "wide"})
        for sc in m["screenshots"]:
            self.assertTrue(finders.find(sc["src"].replace("/static/", "", 1)), sc["src"])
        self.assertIs(m["prefer_related_applications"], False)
        self.assertEqual(m["related_applications"][0]["id"], "com.onrender.artibook.twa")
        for icon in m["icons"]:                                          # every icon really exists and is a PNG
            path = finders.find(icon["src"].replace("/static/", "", 1))
            self.assertTrue(path, icon["src"])
            self.assertEqual(open(path, "rb").read(8), b"\x89PNG\r\n\x1a\n")

    def test_service_worker(self):
        r = self.client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r["Content-Type"])
        self.assertEqual(r["Service-Worker-Allowed"], "/")
        self.assertIn("no-cache", r["Cache-Control"])                   # so updates reach installed apps
        js = r.content.decode()
        self.assertIn('const OFFLINE_URL = "/offline/"', js)
        self.assertIn('if (req.method !== "GET") return;', js)           # never touches posting/sending
        self.assertNotIn("/messages/", js)                               # never stores private pages
        self.assertEqual(self.client.get("/offline/").status_code, 200)  # works without logging in

    def test_pages_link_the_app(self):
        for url in ["/", "/login/"]:
            page = self.client.get(url)
            self.assertContains(page, 'rel="manifest"')
            self.assertContains(page, "serviceWorker.register('/sw.js'")
        u = User.objects.create_user("app", password="pw-test-123")
        self.client.force_login(u)
        self.assertContains(self.client.get("/feed/"), 'rel="manifest"')
        self.assertContains(self.client.get("/settings/app/"), "Install Artibook")
        self.assertContains(self.client.get("/u/app/"), "data-install-app")

    def test_admins_can_load_app_files(self):
        boss = User.objects.create_superuser("boss2", "", "pw-test-123")
        self.client.force_login(boss)
        for url in ["/manifest.webmanifest", "/sw.js", "/offline/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


class AndroidAppLinkTests(TestCase):
    def test_asset_links(self):
        import os
        from unittest.mock import patch
        self.assertEqual(self.client.get("/.well-known/assetlinks.json").json(), [])     # not set up yet: empty, valid
        env = {"ANDROID_PACKAGE_NAME": "com.artibook.app", "ANDROID_CERT_SHA256": "ab:cd:ef, 12:34"}
        with patch.dict(os.environ, env):
            d = self.client.get("/.well-known/assetlinks.json").json()
        self.assertEqual(d[0]["target"]["package_name"], "com.artibook.app")
        self.assertEqual(d[0]["target"]["sha256_cert_fingerprints"], ["AB:CD:EF", "12:34"])
        self.assertEqual(d[0]["relation"], ["delegate_permission/common.handle_all_urls"])


class GetAppTests(TestCase):
    def test_get_app_page_and_apk(self):
        from django.contrib.staticfiles import finders
        page = self.client.get("/app/")                                   # works for visitors, no login
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'download="Artibook.apk"')
        self.assertContains(page, "com.onrender.artibook.twa")
        self.assertContains(page, "Add to Home Screen")
        apk = finders.find("core/app/Artibook.apk")
        self.assertTrue(apk)
        data = open(apk, "rb").read()
        self.assertEqual(data[:2], b"PK")                                 # an APK is a zip file
        import hashlib
        self.assertContains(page, hashlib.sha256(data).hexdigest())      # checksum shown matches the file
        self.assertContains(self.client.get("/"), 'href="/app/"')

    def test_apk_mime_type(self):
        import mimetypes
        self.assertEqual(mimetypes.guess_type("Artibook.apk")[0], "application/vnd.android.package-archive")

    def test_admins_can_open_get_app(self):
        admin = User.objects.create_superuser("adm3", "", "pw-test-123")
        self.client.force_login(admin)
        self.assertEqual(self.client.get("/app/").status_code, 200)
