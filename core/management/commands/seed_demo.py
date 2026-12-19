"""Fill the database with demo builders, projects and posts.

Usage:  python manage.py seed_demo
Every demo account uses the password "artibook123".
"""
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from core.models import Comment, Friendship, PlanStep, Post, Project

PEOPLE = [
    ("demo", "Demo", "User", "Exploring Artibook", "Kathmandu"),
    ("sita", "Sita", "Rai", "Founder · AgriTech", "Pokhara"),
    ("arjun", "Arjun", "Gurung", "Hardware tinkerer", "Lalitpur"),
    ("maya", "Maya", "Shrestha", "Product designer & startup mentor", "Bhaktapur"),
]

PROJECTS = [
    ("sita", "FarmLink", "Connect small farmers directly with city restaurants.", "business", "building", "public",
     ["Interview 20 farmers", "List 5 pilot restaurants", "Build ordering MVP", "Run 4-week pilot"], 2),
    ("arjun", "SolarPack", "A foldable solar backpack that charges laptops.", "innovation", "planning", "public",
     ["Choose panel supplier", "Prototype frame", "Battery safety test"], 1),
    ("maya", "Mentor Match", "Pair first-time founders with experienced mentors.", "idea", "idea", "friends",
     ["Write problem statement", "Survey 50 founders"], 0),
    ("demo", "My first idea", "A place to try out Artibook's planner.", "idea", "planning", "private",
     ["Describe the idea", "Find 3 people to ask for feedback", "Decide next step"], 1),
]

POSTS = [
    ("sita", "business", "We just signed our 3rd pilot restaurant for FarmLink! Lesson so far: chefs care more about consistency than price.", "FarmLink"),
    ("arjun", "innovation", "Testing flexible CIGS panels vs. rigid mono panels for SolarPack. Flexible is 40% lighter but 25% less efficient. Which trade-off would you pick?", "SolarPack"),
    ("maya", "idea", "Idea: a 'failure log' that founders share publicly so others can learn from what didn't work. Would you use it?", None),
    ("sita", "idea", "What if local co-ops could pool their delivery trucks with an app? Half-empty trucks are a huge waste.", None),
]


class Command(BaseCommand):
    help = "Create demo users, projects and posts"

    def handle(self, *args, **opts):
        users = {}
        for username, first, last, headline, loc in PEOPLE:
            u, created = User.objects.get_or_create(username=username, defaults={
                "first_name": first, "last_name": last, "email": f"{username}@example.com"})
            if created:
                u.set_password("artibook123")
                u.save()
            u.profile.headline, u.profile.location = headline, loc
            u.profile.save()
            users[username] = u

        projects = {}
        for owner, title, summary, cat, stage, vis, steps, done in PROJECTS:
            p, created = Project.objects.get_or_create(owner=users[owner], title=title, defaults={
                "summary": summary, "category": cat, "stage": stage, "visibility": vis})
            if created:
                for i, s in enumerate(steps):
                    PlanStep.objects.create(project=p, title=s, done=i < done,
                                            due_date=date.today() + timedelta(days=7 * (i + 1)))
            projects[title] = p

        if not Post.objects.exists():
            for author, cat, body, proj in POSTS:
                post = Post.objects.create(author=users[author], category=cat, body=body,
                                           project=projects.get(proj))
                post.likes.add(*[u for name, u in users.items() if name != author][:2])
            first = Post.objects.order_by("created").first()
            Comment.objects.create(post=first, author=users["maya"], body="Congrats! How are you handling delivery?")

        for a, b in [("sita", "maya"), ("arjun", "maya"), ("demo", "sita")]:
            Friendship.objects.get_or_create(from_user=users[a], to_user=users[b],
                                             defaults={"status": Friendship.Status.ACCEPTED})
        Friendship.objects.get_or_create(from_user=users["arjun"], to_user=users["demo"])

        self.stdout.write(self.style.SUCCESS("Demo data ready. Log in as 'demo' / 'artibook123'."))
