"""Component Lab: the project's own Storybook as the component harness.

Reads the story index from the Storybook the user already runs (localhost only,
no proxy, no redirects, size-capped) and captures chosen stories as
`/iframe.html?id=<story>&viewMode=story` in their own space under
.ipaud/lab/components/ (runs, baseline, last job), with the same render checks
as pages. Framework-agnostic: React, Vue, Svelte and others render through
Storybook. Installs nothing; without Storybook running, it says so.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

import visual
from visual import CaptureError

SPACE = "components"
STORY_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,199}")  # Storybook's sanitized ids, e.g. button--primary
ROUTE = re.compile(r"/iframe\.html\?id=([a-z0-9][a-z0-9-]{0,199})&viewMode=story(?:&args=([A-Za-z0-9_.:;!+-]{1,250}))?")
# Storybook's URL syntax for args and globals (key:value;key:value). Values kept to
# what Storybook itself accepts from a URL: plain words, numbers, !true, !false, !null.
ARG_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,39}")
ARG_VALUE = re.compile(r"!true|!false|!null|-?[0-9]{1,9}(?:\.[0-9]{1,6})?|[A-Za-z0-9 _-]{1,60}")
UNSAFE_KEYS = {"__proto__", "constructor", "prototype"}
MAX_ARGS = 8
MAX_ARGS_TEXT = 250  # the args route must stay under check_target's 300 characters
GLOBAL_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,40}")
STATES = ("focus", "hover")
INDEX_PATHS = ("/index.json", "/stories.json")  # Storybook 7+, then 6
MAX_INDEX_BYTES = 5 * 1024 * 1024
MAX_STORIES = 2000
FETCH_TIMEOUT = 5  # per socket read
FETCH_DEADLINE = 10  # whole index: a drip-fed answer must not hold a thread
CHUNK = 64 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect could leave localhost: treat it as an error


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _text(value: object, limit: int = 200) -> str:
    return "".join(ch for ch in value[:limit] if ch.isprintable()) if isinstance(value, str) else ""


def _read_capped(res, deadline: float) -> bytes:
    chunks, size = [], 0
    while chunk := res.read(CHUNK):
        size += len(chunk)
        if size > MAX_INDEX_BYTES:
            raise CaptureError(f"story index over {MAX_INDEX_BYTES // (1024 * 1024)} MB")
        if time.monotonic() > deadline:
            raise CaptureError(f"Storybook took over {FETCH_DEADLINE} s to send its story index")
        chunks.append(chunk)
    return b"".join(chunks)


def _import_path(value: object) -> str:
    """The story file as Storybook names it (./src/Button.stories.tsx); '' if odd."""
    return value if isinstance(value, str) and len(value) <= 300 and value.isprintable() else ""


def _get_json(url: str):
    """Parsed JSON, or None when the server answers 404 (try the next index)."""
    try:
        with _OPENER.open(urllib.request.Request(url, headers={"Accept": "application/json"}),
                          timeout=FETCH_TIMEOUT) as res:
            blob = _read_capped(res, time.monotonic() + FETCH_DEADLINE)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise CaptureError(f"Storybook answered {exc.code} for {url}") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise CaptureError(f"could not reach Storybook at {url}: {str(reason)[:200]}. Is it running?") from None
    try:
        return json.loads(blob)
    except (ValueError, RecursionError):
        raise CaptureError(f"{url} is not JSON: is this a Storybook?") from None


def parse_index(data) -> tuple[list[dict], bool]:
    """Stories from index.json (v4/v5 `entries`) or stories.json (v3 `stories`);
    docs pages and malformed entries are skipped. (stories, truncated)."""
    entries = data.get("entries", data.get("stories")) if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise CaptureError("the story index has no entries")
    out = []
    for e in entries.values():
        if not isinstance(e, dict) or e.get("type", "story") != "story":
            continue
        sid = e.get("id")
        if not isinstance(sid, str) or not STORY_ID.fullmatch(sid):
            continue
        if len(out) == MAX_STORIES:
            return out, True
        out.append({"id": sid, "title": _text(e.get("title")), "name": _text(e.get("name")),
                    "import_path": _import_path(e.get("importPath"))})
    return out, False


def stories(body: dict) -> dict:
    base, _ = visual.check_target({"base_url": body.get("base_url"), "routes": ["/"]})
    for path in INDEX_PATHS:
        data = _get_json(base.rstrip("/") + path)
        if data is not None:
            found, truncated = parse_index(data)
            return {"base_url": base, "index": path, "stories": found, "truncated": truncated}
    raise CaptureError(f"no story index at {base} ({' or '.join(INDEX_PATHS)}): is Storybook running there?")


def story_args(text: object) -> str:
    """'disabled: !true; label: Long label' -> 'disabled:!true;label:Long+label' ('' for none)."""
    if text is None or text == "":
        return ""
    if not isinstance(text, str) or len(text) > MAX_ARGS_TEXT:
        raise CaptureError(f"args: at most {MAX_ARGS_TEXT} characters")
    pairs = [p.strip() for p in text.split(";") if p.strip()]
    if len(pairs) > MAX_ARGS:
        raise CaptureError(f"args: at most {MAX_ARGS} key:value pairs")
    out = []
    for p in pairs:
        key, sep, value = (s.strip() for s in p.partition(":"))
        if not sep or not ARG_KEY.fullmatch(key) or not ARG_VALUE.fullmatch(value) \
                or UNSAFE_KEYS & set(key.split(".")):
            raise CaptureError(f"args are key:value pairs separated by ';', values a word, a number, "
                               f"!true, !false or !null: {p[:40]!r}")
        out.append(f"{key}:{value.replace(' ', '+')}")
    return ";".join(out)


def story_options(body: dict) -> dict:
    """Theme global (Storybook toolbar) and interaction states for a story capture."""
    g = body.get("theme_global")
    if g in (None, {}) or (isinstance(g, dict) and not g.get("name")):
        globals_ = None
    elif isinstance(g, dict) and all(isinstance(g.get(k), str) and GLOBAL_TOKEN.fullmatch(g[k]) for k in ("name", "light", "dark")):
        globals_ = {k: g[k] for k in ("name", "light", "dark")}
    else:
        raise CaptureError("theme global: a name and a light and dark value, letters, digits, '-' or '_'")
    states = body.get("states", [])
    if not isinstance(states, list) or not all(isinstance(s, str) and s in STATES for s in states):
        raise CaptureError(f"states: {' and/or '.join(STATES)}")
    return {"globals": globals_, "states": [s for s in STATES if s in states]}


def job_body(body: dict) -> dict:
    ids = body.get("stories")
    args = story_args(body.get("args"))
    most = visual.MAX_ROUTES // 2 if args else visual.MAX_ROUTES
    if not isinstance(ids, list) or not 1 <= len(ids) <= most:
        raise CaptureError(f"choose 1-{most} stories{' (each is captured twice: as is and with the args)' if args else ''}")
    if not all(isinstance(i, str) and STORY_ID.fullmatch(i) for i in ids):
        raise CaptureError("story ids are lowercase letters, digits and dashes")
    routes = []
    for i in ids:
        routes.append(f"/iframe.html?id={i}&viewMode=story")
        if args:
            routes.append(f"/iframe.html?id={i}&viewMode=story&args={args}")
            if len(routes[-1]) > 300:
                raise CaptureError(f"args too long for story {i[:40]}: shorten them")
    return {**body, "routes": routes}


def capture(project: Path, body: dict, playwright_dir: str | None, node: str | None) -> dict:
    job = job_body(body)
    # The index check fails fast on a base that is not Storybook (each shot would
    # otherwise wait the full navigation timeout) and on ids it does not have.
    options = story_options(body)
    known = {s["id"]: s for s in stories(body)["stories"]}
    missing = [i for i in body["stories"] if i not in known]
    if missing:
        raise CaptureError(f"not in the story index: {', '.join(missing[:5])}")
    # Kept in run.json so rendered evidence can tie each story to its component's files.
    meta = {"stories": {i: {k: known[i][k] for k in ("title", "name", "import_path")} for i in body["stories"]}}
    return visual.capture(project, job, playwright_dir, node, space=SPACE, storybook=options, run_meta=meta)


NAME_FILLERS = {"index", "styles", "style", "stories", "story", "module"}
# Folder names that say nothing about which component a file belongs to.
GENERIC_DIRS = {"", "..", "src", "source", "components", "component", "ui", "app", "lib", "pages", "views",
                "shared", "common", "styles", "stories"}
MAX_PATH = 300


def component_name(path: str) -> str:
    """Button for src/Button.tsx, Button.module.css, Button.stories.tsx and
    Button/index.tsx; lowercased, dashes and underscores dropped; '' when the
    name would be a generic folder (src/index.ts) or the path is odd."""
    if not isinstance(path, str) or len(path) > MAX_PATH:
        return ""
    parts = [p for p in unicodedata.normalize("NFC", path).replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts:
        return ""
    stem = parts[-1].split(".")[0]
    if stem.lower() in NAME_FILLERS:
        stem = parts[-2] if len(parts) > 1 else ""
    name = re.sub(r"[-_\s]", "", stem).lower()
    return "" if name in GENERIC_DIRS or name in NAME_FILLERS else name


def story_component(meta: object) -> str:
    """Component a story renders: its story file's name, else its title's last part."""
    if not isinstance(meta, dict):
        return ""
    path = meta.get("import_path")
    title = meta.get("title")
    name = component_name(path) if isinstance(path, str) and path else ""
    return name or (component_name(title.rsplit("/", 1)[-1]) if isinstance(title, str) and len(title) <= MAX_PATH else "")


def saved_stories(job: dict | None) -> list[str]:
    return list(dict.fromkeys(m.group(1) for r in (job or {}).get("routes", []) if (m := ROUTE.fullmatch(r))))


def saved_form(job: dict | None) -> dict:
    """What the last story capture used, for the form: stories, args, theme global, states."""
    routes = (job or {}).get("routes", [])
    args = next((m.group(2) for r in routes if (m := ROUTE.fullmatch(r)) and m.group(2)), "")
    saved = (job or {}).get("storybook")
    saved = saved if isinstance(saved, dict) else {}
    try:
        options = story_options({"theme_global": saved.get("globals"), "states": saved.get("states", [])})
    except CaptureError:
        options = {"globals": None, "states": []}
    return {"stories": saved_stories(job), "args": args.replace("+", " "), **options}
