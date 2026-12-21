"""Make Artibook installable as an app (a Progressive Web App).

- /manifest.webmanifest  tells phones and computers the app's name, icons, colours and to open full screen
- /sw.js                 the service worker: keeps CSS/JS/icons for fast loading, shows a friendly page offline
- /offline/              that friendly page

Private pages (feeds, chats, profiles) are never stored on the device, only the app's design files.
"""
import hashlib
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.views.decorators.cache import cache_control

THEME = "#0b0d17"
ANDROID_PACKAGE = __import__("os").environ.get("ANDROID_PACKAGE_NAME", "com.onrender.artibook.twa")
STATIC_DIR = Path(__file__).resolve().parent / "static" / "core"


def _version():
    """Changes whenever the app's design files change, so installed apps pick up updates."""
    h = hashlib.sha1()
    for f in sorted(STATIC_DIR.rglob("*")) + [Path(__file__), Path(__file__).parent / "templates" / "pwa" / "sw.js"]:
        if f.is_file():
            h.update(f.name.encode())
            h.update(str(int(f.stat().st_mtime)).encode())
    return h.hexdigest()[:12]


@cache_control(max_age=3600)
def manifest(request):
    icon = lambda name: static(f"core/icons/{name}")   # noqa: E731
    data = {
        "id": "/",
        "name": "Artibook",
        "short_name": "Artibook",
        "description": "Save your projects, plan them step by step, and share ideas, innovation and business with builders like you.",
        "start_url": "/?source=app",
        "scope": "/",
        "display": "standalone",
        "display_override": ["window-controls-overlay", "standalone"],
        "orientation": "any",
        "background_color": THEME,
        "theme_color": THEME,
        "lang": "en",
        "dir": "ltr",
        "categories": ["social", "productivity", "business"],
        "icons": [
            {"src": icon("icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": icon("icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": icon("maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        # shown on install prompts and store listings
        "screenshots": [
            {"src": static("core/screenshots/phone-home.jpg"), "sizes": "444x962", "type": "image/jpeg",
             "form_factor": "narrow", "label": "Artibook home screen on a phone"},
            {"src": static("core/screenshots/desktop-home.jpg"), "sizes": "808x505", "type": "image/jpeg",
             "form_factor": "wide", "label": "Artibook home screen on a computer"},
        ],
        # the Android app is the same Artibook, so browsers may keep offering the web app too
        "prefer_related_applications": False,
        "related_applications": [
            {"platform": "play", "id": ANDROID_PACKAGE,
             "url": f"https://play.google.com/store/apps/details?id={ANDROID_PACKAGE}"},
        ],
        "shortcuts": [   # long-press the app icon
            {"name": "Share an idea", "short_name": "Post", "url": "/new/?source=app", "icons": [{"src": icon("icon-192.png"), "sizes": "192x192"}]},
            {"name": "Messages", "url": "/messages/?source=app", "icons": [{"src": icon("icon-192.png"), "sizes": "192x192"}]},
            {"name": "Go live", "url": "/live/?source=app", "icons": [{"src": icon("icon-192.png"), "sizes": "192x192"}]},
            {"name": "My projects", "url": "/projects/?source=app", "icons": [{"src": icon("icon-192.png"), "sizes": "192x192"}]},
        ],
    }
    return JsonResponse(data, content_type="application/manifest+json", json_dumps_params={"indent": 2})


@cache_control(no_cache=True, max_age=0)
def service_worker(request):
    js = render_to_string("pwa/sw.js", {
        "version": _version(),
        "offline_url": "/offline/",
        "precache": [static(f"core/icons/{n}") for n in ("icon-192.png", "icon-512.png", "favicon-32.png")],
    })
    resp = HttpResponse(js, content_type="application/javascript; charset=utf-8")
    resp["Service-Worker-Allowed"] = "/"
    return resp


@cache_control(max_age=3600)
def offline(request):
    return render(request, "pwa/offline.html", {"theme": THEME})


def asset_links(request):
    """/.well-known/assetlinks.json — proves the Android app (APK) and this website belong together,
    so the app opens full screen without a browser bar.

    Set on the server, from the values the APK builder (PWABuilder or Bubblewrap) gives you:
      ANDROID_PACKAGE_NAME       e.g. "com.artibook.app"
      ANDROID_CERT_SHA256        the signing key fingerprint(s), comma-separated, e.g. "AB:CD:..."
    """
    import os
    package = os.environ.get("ANDROID_PACKAGE_NAME", "").strip()
    prints = [p.strip().upper() for p in os.environ.get("ANDROID_CERT_SHA256", "").split(",") if p.strip()]
    data = []
    if package and prints:
        data = [{
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": package, "sha256_cert_fingerprints": prints},
        }]
    return JsonResponse(data, safe=False)


# ---------------------------------------------------------------- downloadable Android app

APK_STATIC_PATH = "core/app/Artibook.apk"
APP_VERSION = "1.0.0"
_apk_info = None


def apk_info():
    """Size and SHA-256 checksum of the APK we offer (worked out once per server start)."""
    global _apk_info
    if _apk_info is None:
        f = STATIC_DIR / "app" / "Artibook.apk"
        if f.exists():
            data = f.read_bytes()
            _apk_info = {"size_mb": f"{len(data) / 1048576:.1f}", "sha256": hashlib.sha256(data).hexdigest()}
        else:
            _apk_info = {}
    return _apk_info


def get_app(request):
    """/app/ — download the Android app, or install Artibook on iPhone and computers."""
    return render(request, "pwa/get_app.html", {
        "apk_url": static(APK_STATIC_PATH), "apk": apk_info(), "version": APP_VERSION,
        "package": ANDROID_PACKAGE, "site": request.build_absolute_uri("/app/"),
    })
