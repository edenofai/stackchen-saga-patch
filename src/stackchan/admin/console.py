"""The /admin page: edit prompts and settings in a browser. Its API takes the robot's token as a bearer token."""

import json
import os
import time
from pathlib import Path

from aiohttp import web

from .. import llm
from ..prompts import REGISTRY
from ..settings import Conflict, Invalid, SettingsFile, schema, settings, validate
from ..status import Log, row
from ..tools import NATIVE_GESTURES, Toolbox, system_prompt


WEB = Path(__file__).with_name("web")
# The README's banner, served from the project folder.
BANNER = Path(__file__).resolve().parents[3] / "docs" / "banners" / "pocket-kaiju-hero.webp"
# The page's stylesheets and modules, by their path under /admin/, and the banner. FileResponse types them from
# Python's built-in table, not the system's, so modules always get the JavaScript type they need to load.
FILES = {**{path.relative_to(WEB).as_posix(): path for path in WEB.rglob("*") if path.suffix in (".css", ".js")},
         "banner.webp": BANNER}


class Admin:
    def __init__(self, prompts, settings_file=None, log=None, running=None):
        """running: the settings the bridge runs with, which a save updates."""
        self.prompts = prompts
        self.settings_file = settings_file or SettingsFile()
        self.running = running or settings
        self.log = log or Log()  # main() also hands it every log record
        self.started = time.time()
        self.backend = self.robots = None

    def register(self, app, authorized, backend=None, robots=None):
        """authorized(request) is the bridge's check that a request carries its token."""
        self.backend, self.robots = backend, robots

        def authorize(handler):
            async def checked(request):
                if not authorized(request):
                    return problem(401, "Wrong or missing token")
                return await handler(request)
            return checked

        app.router.add_get("/admin", self.page)
        app.router.add_get("/admin/", self.page)
        for name in FILES:
            app.router.add_get(f"/admin/{name}", self.asset)
        app.router.add_get("/admin/api/status", authorize(self.status))
        app.router.add_get("/admin/api/prompts", authorize(self.list_prompts))
        app.router.add_put("/admin/api/prompts/{name:.+}", authorize(self.save_prompt))
        app.router.add_get("/admin/api/preview", authorize(self.preview))
        app.router.add_get("/admin/api/settings", authorize(self.read_settings))
        app.router.add_put("/admin/api/settings", authorize(self.save_settings))
        app.router.add_get("/admin/api/models", authorize(self.models))

    async def page(self, request):
        return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    async def asset(self, request):  # FileResponse answers 404 itself when the file is missing
        return web.FileResponse(FILES[request.path.removeprefix("/admin/")], headers={"Cache-Control": "no-cache"})

    async def status(self, request):
        """Home: the running bridge, the robots it has seen, and the log lines numbered above ?after=."""
        try:
            after = int(request.query.get("after", "0"))
        except ValueError:
            return problem(400, "after must be a log line number")
        bridge = [*(await self.backend.describe() if self.backend else []), *self.settings_rows()]
        return web.json_response({"now": time.time(), "started": self.started, "bridge": bridge,
                                  "robots": self.robots.report() if self.robots else [],
                                  "log": self.log.since(after)})

    def settings_rows(self):
        """A warning row when settings.json differs from what the bridge runs with, else no row."""
        try:
            data, _ = self.settings_file.read()
        except (OSError, ValueError):
            return [row("settings.json", "Unreadable", "Fix it before the bridge next starts", problem=True)]
        if data != self.running.model_dump(mode="json"):
            return [row("settings.json", "Changed since the bridge started", "Restart the bridge to apply it",
                        problem=True)]
        return []

    async def list_prompts(self, request):
        return web.json_response({"prompts": self.prompts.catalog()})

    async def save_prompt(self, request):
        name = request.match_info["name"]
        if name not in REGISTRY:
            return problem(404, f"No prompt named {name}")
        body = await json_body(request)
        if not isinstance(body.get("text"), str):
            return problem(400, "Send the prompt as {\"text\": ...}")
        return saved(lambda if_match: self.prompts.save(name, body["text"], if_match), request)

    async def preview(self, request):
        """The system prompt and tools a backend sends, from the saved prompts, for a robot with the Saga patch."""
        backend = request.query.get("backend", "local")
        if backend not in ("local", "realtime"):
            return problem(400, "backend must be local or realtime")
        enabled = self.running.tools
        search = request.query["search"] == "1" if "search" in request.query else enabled.search_web
        preview_tools = enabled.model_copy(update={"search_web": search})
        self.prompts.reload()
        return web.json_response({
            "backend": backend, "search": search,
            "system": system_prompt(self.prompts, search, spoken=backend == "local", enabled=preview_tools),
            "tools": Toolbox.tool_specs(search, head=True, camera=True,
                                        native_tools=NATIVE_GESTURES.values(), enabled=preview_tools),
        })

    async def read_settings(self, request):
        try:
            data, tag = self.settings_file.read()
        except (OSError, ValueError) as exc:
            return problem(500, f"Can't read settings.json ({exc}). Fix the file, then try again.")
        # After a save only the settings that wait for a restart can differ, unless the file was edited by hand.
        running = self.running.model_dump(mode="json")
        return web.json_response({"data": data, "schema": schema(), "restart_needed": data != running,
                                  "tavily_available": bool(os.environ.get("TAVILY_API_KEY"))},
                                 headers={"ETag": tag})

    async def save_settings(self, request):
        body = await json_body(request)
        if not isinstance(body.get("data"), dict):
            return problem(400, "Send the settings as {\"data\": {...}}")

        def save(if_match):
            errors = []
            try:
                validated = validate(body["data"])
            except Invalid as exc:
                errors = exc.errors
            local = body["data"].get("local")  # the raw data, so this shows beside any validation errors
            if isinstance(local, dict) and local.get("web_search") == "tavily" and not os.environ.get("TAVILY_API_KEY"):
                errors.append({"path": "local.web_search", "message": "Set TAVILY_API_KEY in .env to use Tavily"})
            if errors:
                raise Invalid(errors)
            tag = self.settings_file.save(body["data"], if_match)
            self.running.apply(validated)
            return tag

        return saved(save, request)

    async def models(self, request):
        """The models the server at ?url= lists, for the local model dropdown: the page's base URL, saved or not."""
        url = request.query.get("url", "")
        listed = await llm.models(url)
        if listed is None:
            return web.json_response({"models": [], "error": f"No OpenAI-compatible server answers at {url}. "
                                                            "Check the base URL, or start the server."})
        return web.json_response({"models": listed})


async def json_body(request):
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text=json.dumps({"error": "Send JSON"}), content_type="application/json") from None
    return body if isinstance(body, dict) else {}


def problem(status, error, **fields):
    return web.json_response({"error": error, **fields}, status=status)


def saved(save, request):
    """Run save(if_match) under HTTP's optimistic concurrency: 428 without If-Match, 412 if the file moved on."""
    if_match = request.headers.get("If-Match")
    if not if_match:
        return problem(428, "Send If-Match with the ETag you last read")
    try:
        tag = save(if_match)
    except Invalid as exc:
        return problem(400, "Not saved: fix the highlighted fields", errors=exc.errors)
    except Conflict:
        return problem(412, "The file changed since you opened it")
    return web.json_response({"etag": tag}, headers={"ETag": tag})
