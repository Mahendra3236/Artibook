# Artibook

A social network for builders: save your projects, plan them step by step, and share ideas,
innovation and business insights with friends. Built with Python and Django.

## Features

- **Feed** of ideas with 12 categories, photos and videos, "Inspire" likes and comments
- **Projects** with step-by-step plans, progress bars and privacy (only me / friends / everyone)
- **Messenger**: one-to-one and group chats, typing bubble, Sent / Delivered / Seen, edit, unsend, delete for you
- **Video meetings** you join with a link, and **Live** streaming (WebRTC, no media server needed)
- **Friends**, notifications, blocking, and a full **Settings** page (privacy, meetings, theme: dark / light / system)
- **Admin panel** (`/panel/`): dashboard, live activity log, user management, moderation

## Run it on your computer

```powershell
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # optional: demo users, projects and posts
python manage.py createsuperuser    # your administrator account
python manage.py runserver
```

Open http://127.0.0.1:8000. Demo accounts (`demo`, `sita`, `arjun`, `maya`) all use the password `artibook123`,
so only use them on your own computer. Administrators log in at the same page and land in the admin panel.

Run the tests with `python manage.py test core`.

## Put it on GitHub

The `.gitignore` file keeps private things out of GitHub: the database (`db.sqlite3`), uploaded photos
and videos (`media/`) and your local secret key (`.secret_key`).

1. On github.com, create a new **empty** repository (no README), for example `artibook`. Private is recommended.
2. In this folder:

```powershell
git remote add origin https://github.com/<your-username>/artibook.git
git push -u origin main
```

## Put it online (Render, free plan)

GitHub stores the code; a host runs it. This project is ready for [Render](https://render.com):

1. Sign in to Render with GitHub, then choose **New > Blueprint** and pick your `artibook` repository.
2. Render reads `render.yaml`: it creates the website and a free PostgreSQL database, makes a secret key,
   runs `bash build.sh` (install, collect static files, migrate) and starts the site with `gunicorn`.
3. Create your admin account: in Render, open the web service's **Environment** tab and add
   `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL` and `DJANGO_SUPERUSER_PASSWORD`, then save
   (Render redeploys and `build.sh` creates the account). Afterwards delete the password setting.
   (On paid plans you can also run `python manage.py createsuperuser` in the **Shell** tab.)

Every `git push` to GitHub then updates the live site automatically.

### Settings on the server (environment variables)

| Name | What it is |
|---|---|
| `DJANGO_SECRET_KEY` | Long random secret. Render's blueprint generates it. Never put it in the code. |
| `DJANGO_DEBUG` | `0` on a server (the default on Render). Never `1` on a public site. |
| `DJANGO_ALLOWED_HOSTS` | Extra domains, comma-separated (Render's own address is added automatically). |
| `DATABASE_URL` | PostgreSQL address. Without it, SQLite is used. |
| `DJANGO_SERVE_MEDIA` | `1` (default) lets Django serve uploaded photos/videos. |
| `GITHUB_TOKEN` | Optional. Raises GitHub's limit for the GitHub section on profiles. |
| `ANDROID_PACKAGE_NAME` | For the Android app (APK), e.g. `com.artibook.app`. |
| `ANDROID_CERT_SHA256` | For the Android app: the signing key fingerprint from PWABuilder/Bubblewrap. |

### Good to know before going public

- **Uploaded photos and videos** are saved on the server's disk. On Render's free plan that disk is wiped on every
  deploy, so uploads disappear. For a real launch, add a Render disk (paid) or cloud storage (e.g. S3, Cloudinary).
- **Video calls and Live** connect browsers directly using public STUN servers. Some strict networks
  (offices, some mobile carriers) also need a TURN relay server.
- The free Render plan sleeps when unused, so the first visit after a while takes ~30 seconds.

## Project layout

```
artibook/            settings and root URLs
core/models.py       all data: profiles, projects, posts, chats, meetings, settings, activity log
core/views.py        feed, projects, profiles, friends
core/messenger.py    chats      core/meet.py   video meetings      core/live.py   live streams
core/panel.py        admin panel                core/settings_views.py   Settings page
core/templates/      HTML       core/static/core/   CSS and JavaScript
core/tests.py        automated tests
build.sh, render.yaml   deployment
```
