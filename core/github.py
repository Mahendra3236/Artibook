"""Show a member's GitHub profile and projects inside Artibook.

Data comes from GitHub's public REST API (no login needed) and is cached in the database for a few
hours: without a token GitHub allows only 60 requests per hour per server. Set GITHUB_TOKEN on the
server to raise that to 5,000. Only public information is shown.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from html import escape
from html.parser import HTMLParser

from django.contrib.auth.models import User
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import GitHubCache, is_blocked

API = "https://api.github.com"
FRESH_FOR = timedelta(hours=6)
REPO_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


# ---------------------------------------------------------------- fetching

def _get(path, accept="application/vnd.github+json"):
    """Call the GitHub API. Returns (status, data)."""
    headers = {"Accept": accept, "User-Agent": "Artibook", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(API + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            body = r.read(400_000)                       # never read more than ~400 KB
            text = body.decode("utf-8", "replace")
            return 200, (text if accept.endswith("html") else json.loads(text))
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return 503, None


def cached(key, path, accept="application/vnd.github+json"):
    """Fresh cached copy, else fetch. If GitHub fails, fall back to the last good copy we have."""
    row = GitHubCache.objects.filter(key=key).first()
    if row and timezone.now() - row.fetched < FRESH_FOR:
        return row.status, row.data
    status, data = _get(path, accept)
    if status == 200 or status == 404:
        GitHubCache.objects.update_or_create(key=key, defaults={"data": data, "status": status})
        return status, data
    if row and row.status == 200:                          # rate-limited / offline: show the older copy
        return 200, row.data
    return status, None


def github_user(username):
    return cached(f"user:{username.lower()}", f"/users/{urllib.parse.quote(username)}")


def github_repos(username):
    status, repos = cached(f"repos:{username.lower()}",
                           f"/users/{urllib.parse.quote(username)}/repos?sort=pushed&per_page=100&type=owner")
    if status != 200 or not isinstance(repos, list):
        return status, []
    out = []
    for r in repos:                       # copies, so the cached data is never changed
        r = dict(r)
        r["pushed"] = parse_datetime(r.get("pushed_at") or "") if r.get("pushed_at") else None
        out.append(r)
    return 200, out


# ---------------------------------------------------------------- README cleaning

class _Clean(HTMLParser):
    """Keeps a small set of safe formatting tags from a README; drops everything else."""
    KEEP = {"p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "b", "em", "i", "del", "s",
            "code", "pre", "blockquote", "a", "img", "table", "thead", "tbody", "tr", "th", "td", "div", "span",
            "details", "summary", "sup", "sub", "kbd"}
    DROP_WITH_CONTENT = {"script", "style", "iframe", "object", "embed", "form", "svg", "math", "template", "noscript"}
    VOID = {"br", "hr", "img"}

    def __init__(self, base_href, base_src):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.base_href, self.base_src = [], 0, base_href, base_src

    def _url(self, value, base, images=False):
        value = (value or "").strip()
        if value.startswith("#"):
            return None if images else value
        if value.startswith("//"):
            value = "https:" + value
        if not re.match(r"^https?://", value, re.I):
            if re.match(r"^[a-z][a-z0-9+.-]*:", value, re.I):     # javascript:, data:, etc.
                return None
            value = urllib.parse.urljoin(base, value)
        return value if value.lower().startswith(("https://", "http://")) else None

    def handle_starttag(self, tag, attrs):
        if tag in self.DROP_WITH_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in self.KEEP:
            return
        a = dict(attrs)
        keep = ""
        if tag == "a":
            href = self._url(a.get("href"), self.base_href)
            if href:
                keep = f' href="{escape(href)}"' + ("" if href.startswith("#") else ' target="_blank" rel="noopener nofollow ugc"')
        elif tag == "img":
            src = self._url(a.get("src") or a.get("data-canonical-src"), self.base_src, images=True)
            if not src:
                return
            keep = f' src="{escape(src)}" alt="{escape(a.get("alt") or "")}" loading="lazy"'
        elif tag in ("td", "th") and a.get("align") in ("left", "right", "center"):
            keep = f' style="text-align:{a["align"]}"'
        self.out.append(f"<{tag}{keep}>")

    def handle_endtag(self, tag):
        if tag in self.DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if not self.skip and tag in self.KEEP and tag not in self.VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(escape(data))


def clean_readme(html, owner, repo, branch):
    c = _Clean(f"https://github.com/{owner}/{repo}/blob/{branch}/",
               f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/")
    c.feed(html or "")
    c.close()
    return "".join(c.out)


# ---------------------------------------------------------------- pages

def _member(request, username):
    """The Artibook member whose GitHub we show, respecting blocks and their switch."""
    person = get_object_or_404(User.objects.select_related("profile"), username=username, is_staff=False)
    if request.user.is_authenticated and request.user != person and not request.user.is_staff:
        if is_blocked(request.user, person):
            raise Http404
    gh = person.profile.github_username
    if not gh or not person.profile.show_github:
        raise Http404
    return person, gh


def _problem(status):
    return {403: "GitHub is limiting requests right now. Please try again in a little while.",
            429: "GitHub is limiting requests right now. Please try again in a little while.",
            404: "This GitHub account doesn't exist anymore.",
            }.get(status, "Couldn't reach GitHub right now. Please try again later.")


def card(request, username):
    """The GitHub section on a profile (loaded after the page, so profiles stay fast)."""
    person, gh = _member(request, username)
    status, user = github_user(gh)
    if status != 200 or not user:
        return JsonResponse({"html": render_to_string("core/github/_card.html", {"problem": _problem(status), "gh": gh, "person": person}, request=request)})
    _, repos = github_repos(gh)
    own = [r for r in repos if not r.get("fork")]
    top = sorted(own, key=lambda r: (r.get("stargazers_count", 0), r.get("pushed_at") or ""), reverse=True)[:6]
    stars = sum(r.get("stargazers_count", 0) for r in own)
    langs = {}
    for r in own:
        if r.get("language"):
            langs[r["language"]] = langs.get(r["language"], 0) + 1
    top_langs = sorted(langs.items(), key=lambda kv: -kv[1])[:5]
    html = render_to_string("core/github/_card.html", {
        "person": person, "gh": gh, "u": user, "repos": top, "stars": stars, "langs": top_langs,
        "repo_count": user.get("public_repos", len(repos)),
    }, request=request)
    return JsonResponse({"html": html})


def repos(request, username):
    person, gh = _member(request, username)
    status, user = github_user(gh)
    status2, items = github_repos(gh)
    languages = sorted({r["language"] for r in items if r.get("language")})
    return render(request, "core/github/repos.html", {
        "person": person, "gh": gh, "u": user, "repos": items, "languages": languages,
        "problem": None if status == 200 else _problem(status),
    })


def repo(request, username, name):
    person, gh = _member(request, username)
    if not REPO_NAME.match(name):
        raise Http404
    owner, q = gh, urllib.parse.quote
    status, info = cached(f"repo:{owner.lower()}/{name.lower()}", f"/repos/{q(owner)}/{q(name)}")
    if status == 404 or (status == 200 and info and info.get("owner", {}).get("login", "").lower() != owner.lower()):
        raise Http404
    if status != 200 or not info:
        return render(request, "core/github/repo.html", {"person": person, "gh": gh, "name": name, "problem": _problem(status)})
    _, langs = cached(f"langs:{owner.lower()}/{name.lower()}", f"/repos/{q(owner)}/{q(name)}/languages")
    _, commits = cached(f"commits:{owner.lower()}/{name.lower()}", f"/repos/{q(owner)}/{q(name)}/commits?per_page=6")
    rs, readme_html = cached(f"readme:{owner.lower()}/{name.lower()}", f"/repos/{q(owner)}/{q(name)}/readme",
                             accept="application/vnd.github.html")
    total = sum((langs or {}).values()) or 1
    lang_bars = [{"name": k, "pct": round(100 * v / total, 1)} for k, v in sorted((langs or {}).items(), key=lambda kv: -kv[1])][:8]
    recent = []
    for c in (commits or [])[:6] if isinstance(commits, list) else []:
        msg = (c.get("commit", {}).get("message") or "").splitlines()[0][:120]
        recent.append({"msg": msg, "url": c.get("html_url"), "sha": (c.get("sha") or "")[:7],
                       "when": parse_datetime(c.get("commit", {}).get("author", {}).get("date") or "")})
    info = dict(info)
    info["pushed"] = parse_datetime(info.get("pushed_at") or "") if info.get("pushed_at") else None
    return render(request, "core/github/repo.html", {
        "person": person, "gh": gh, "name": name, "r": info, "langs": lang_bars, "commits": recent,
        "readme": clean_readme(readme_html, owner, info.get("name", name), info.get("default_branch") or "HEAD") if rs == 200 else "",
    })
