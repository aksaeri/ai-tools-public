"""HTTP API. Routes start at /api, /review and /sessions; a proxy in front may add a path prefix
(public_path), which links on the review page include."""
import json
import shutil
from datetime import datetime, timedelta, timezone

from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from . import review as rv
from .store import BadRequest, Conflict, NotFound, SessionStore

PAST_RECEIVING = {"queued", "processing", "review_open", "filing", "filed", "failed"}
MAX_BODY = 50 * 1024 * 1024
HOLD_MIN = 15  # opening or saving the review page keeps auto-file at least this far away


DEFAULT_PORTS = {"http": 80, "https": 443}
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def _origin(url: str):
    """(scheme, host, port) of an Origin header value; None if it isn't one ("null", junk)."""
    try:
        u = urlsplit(url)
        return (u.scheme, u.hostname, u.port or DEFAULT_PORTS.get(u.scheme)) if u.scheme and u.hostname else None
    except ValueError:
        return None


def allowed_origins(settings, hosts) -> set:
    """Pages that may send writes: the public base's scheme and port on each name we answer to;
    our other names (a tailnet's short name) on the default http and https ports; loopback on
    the port this server listens on. Port matters: another local program on 127.0.0.1 is refused."""
    base = _origin(getattr(settings, "public_base", "") or "")
    out = set()
    for h in hosts:
        if base:
            out.add((base[0], h, base[2]))
        if h in LOOPBACK:
            out.add(("http", h, getattr(settings, "port", None)))
        else:
            out |= {(s, h, p) for s, p in DEFAULT_PORTS.items()}
    return out


def create_app(settings, store: SessionStore, queue, people_provider=None, default_name=None,
               context_preview=None) -> FastAPI:
    # No login (the tailnet is the boundary), so: no published API map, answer only to our
    # own names (DNS rebinding), and refuse writes a page on another site sends (CSRF).
    app = FastAPI(title="muesli", docs_url=None, redoc_url=None, openapi_url=None)
    allowed = list(getattr(settings, "allowed_hosts", ()) or ())
    if allowed:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)
        origins = allowed_origins(settings, allowed)

        @app.middleware("http")
        async def _same_site_writes(request: Request, call_next):
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origin = request.headers.get("origin")
                if (request.headers.get("sec-fetch-site") == "cross-site"
                        or (origin is not None and _origin(origin) not in origins)):
                    return JSONResponse({"error": "cross-site request refused"}, status_code=403)
            return await call_next(request)

    @app.exception_handler(BadRequest)
    async def _bad(_, e):
        return JSONResponse({"error": str(e)}, status_code=400)

    @app.exception_handler(NotFound)
    async def _nf(_, e):
        return JSONResponse({"error": f"unknown session {e}"}, status_code=404)

    @app.exception_handler(Conflict)
    async def _conf(_, e):
        return JSONResponse({"error": str(e), **e.payload}, status_code=409)

    token = getattr(settings, "local_token", None)

    @app.get("/api/healthz")
    def healthz(nonce: str | None = None):
        # The Mac's own server proves it's the one the client started (not another program on the port)
        if token and nonce:
            import hashlib
            import hmac
            return {"ok": True, "proof": hmac.new(token.encode(), nonce.encode(), hashlib.sha256).hexdigest()}
        return {"ok": True}

    if token:
        import hmac as _hmac

        @app.middleware("http")
        async def _launch_token(request: Request, call_next):
            # the API takes only the client that started this server; review pages stay openable in a browser
            if request.url.path.startswith("/api/") and request.url.path != "/api/healthz":
                if not _hmac.compare_digest(request.headers.get("x-muesli-token", ""), token):
                    return JSONResponse({"error": "not the client that started this server"}, status_code=401)
            return await call_next(request)

    @app.put("/api/sessions/{sid}/manifest")
    async def put_manifest(sid: str, request: Request):
        store.path(sid)
        try:
            data = json.loads(await request.body())
        except ValueError:
            raise BadRequest("manifest is not JSON")
        if store.exists(sid) and store.state(sid).get("status") in PAST_RECEIVING:
            raise Conflict("session already finished")
        if isinstance(data, dict) and data.get("local") and getattr(settings, "transcriber", "soniox") != "local":
            # a recording kept on the Mac must never be processed here, even if it's misrouted
            return JSONResponse({"error": "this session is kept on its own machine"}, status_code=409)
        store.write_manifest(sid, data)
        return {"ok": True}

    @app.put("/api/sessions/{sid}/chunks/{track}/{name}")
    async def put_chunk(sid: str, track: str, name: str, request: Request):
        stem, _, ext = name.partition(".")
        if not stem.isdigit():
            raise BadRequest(f"bad chunk name {name!r}")
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            raise BadRequest("chunk larger than 50 MB")
        body = await request.body()
        created, digest = store.put_chunk(sid, track, int(stem), ext, body, request.headers.get("x-content-sha256"))
        return JSONResponse({"sha256": digest}, status_code=201 if created else 200)

    @app.post("/api/sessions/{sid}/finish")
    async def finish(sid: str, request: Request):
        if not store.exists(sid):
            raise NotFound(sid)
        status = store.state(sid).get("status")
        if status in PAST_RECEIVING:
            return JSONResponse({"status": status}, status_code=200)
        try:
            counts = json.loads(await request.body() or b"{}").get("chunks", {})
        except (ValueError, AttributeError):
            raise BadRequest("finish body must be JSON with a chunks object")
        missing = store.missing(sid, counts)
        if missing:
            raise Conflict("chunks missing", {"missing": missing})
        if not store.transition(sid, ("receiving",), "queued", chunk_counts=counts):
            return JSONResponse({"status": store.state(sid).get("status")}, status_code=200)
        queue.enqueue(sid, "assemble")
        return JSONResponse({"status": "queued"}, status_code=202)

    @app.get("/api/sessions/{sid}")
    def session_status(sid: str):
        if not store.exists(sid):
            raise NotFound(sid)
        st = store.state(sid)
        return {k: st.get(k) for k in ("status", "review_url", "title", "duration_s", "error", "auto_file_at")}

    def _discard_reviewed(sid: str) -> None:
        """Thrown away at review time: delete the audio, transcripts and names; keep a stub (its
        status 'discarded') so the recording laptop's polling sees it and stops."""
        d = store.path(sid)
        started = store.manifest(sid).get("started_at")
        store.update_state(sid, status="discarded", auto_file_at=None, title=None, review_url=None)
        for p in list(d.iterdir()):
            if p.name in ("state.json", "session.json"):
                continue
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        (d / "session.json").write_text(json.dumps({"id": sid, "started_at": started, "discarded": True}))

    @app.delete("/api/sessions/{sid}")
    def discard(sid: str):
        """The client threw this recording away: delete what it uploaded so far."""
        with store._lock:
            if not store.exists(sid):
                raise NotFound(sid)
            status = store.state(sid).get("status")
            if status != "receiving":
                raise Conflict(f"session is {status}; only a recording still in progress can be discarded")
            shutil.rmtree(store.path(sid))
        return {"deleted": True}

    @app.post("/api/sessions/{sid}/file")
    def file_now(sid: str):
        if not store.exists(sid):
            raise NotFound(sid)
        status = store.state(sid).get("status")
        if status in ("filing", "filed"):
            return JSONResponse({"status": status}, status_code=200)
        if not store.transition(sid, ("review_open",), "filing"):
            status = store.state(sid).get("status")
            if status in ("filing", "filed"):
                return JSONResponse({"status": status}, status_code=200)
            raise Conflict(f"session is {status}, not ready to file")
        queue.enqueue(sid, "file")
        return JSONResponse({"status": "filing"}, status_code=202)

    @app.get("/api/people")
    def people():
        return people_provider() if people_provider else {"people": [], "recent": []}

    def _load(sid, name):
        p = store.path(sid) / name
        if not p.exists():
            raise NotFound(sid)
        return json.loads(p.read_text())

    def _people_names(sid):
        """This call's people (named in the window) first, then recent, then everyone."""
        data = people_provider() if people_provider else {}
        m = store.manifest(sid)
        here = [p["name"] for p in m.get("people") or [] if p.get("name")]
        if m.get("mode") == "in_person":
            here.insert(0, settings.me_name)       # in person the user is one of the voices, but which isn't known
        out = []
        for name in here + [p["name"] for p in data.get("recent", [])] + [p["name"] for p in data.get("people", [])]:
            if name not in out:
                out.append(name)
        return out

    def _hold(sid):
        """Someone is on the review page: don't auto-file under them."""
        with store._lock:
            st = store.state(sid)
            due = st.get("auto_file_at")
            floor = datetime.now(timezone.utc) + timedelta(minutes=HOLD_MIN)
            if st.get("status") == "review_open" and due and datetime.fromisoformat(due) < floor:
                store.update_state(sid, auto_file_at=floor.isoformat())

    @app.get("/review/{sid}", response_class=HTMLResponse)
    def review_page(sid: str):
        if store.exists(sid) and store.state(sid).get("status") == "discarded":
            return rv.render_page(sid=sid, settings=settings, state=store.state(sid), transcript={"turns": []},
                                  review={}, people=[])
        tr, rvw = _load(sid, "transcript.json"), _load(sid, "review.json")
        _hold(sid)
        return rv.render_page(sid=sid, settings=settings, state=store.state(sid), transcript=tr, review=rvw,
                              people=_people_names(sid), started_at=store.manifest(sid).get("started_at"),
                              default_name=default_name)

    @app.post("/review/{sid}")
    async def review_post(sid: str, request: Request):
        if store.exists(sid) and store.state(sid).get("status") == "discarded":
            return HTMLResponse(review_page(sid), status_code=409)
        tr, rvw = _load(sid, "transcript.json"), _load(sid, "review.json")
        form = dict(await request.form())
        with store._lock:  # status is read after the form, and edits land before any filing starts
            if store.state(sid).get("status") in ("filing", "filed"):
                return HTMLResponse(review_page(sid), status_code=409)
            if form.get("action") == "discard":
                if store.state(sid).get("status") != "review_open":
                    return HTMLResponse(review_page(sid), status_code=409)
                _discard_reviewed(sid)
                return RedirectResponse(f"{settings.public_path}/review/{sid}", status_code=303)
            new = rv.apply_form(rvw, form, list(tr["labels"]))
            (store.path(sid) / "review.json").write_text(json.dumps(new, indent=2))
            if form.get("action") == "file":
                if store.transition(sid, ("review_open",), "filing"):
                    queue.enqueue(sid, "file")
            else:
                _hold(sid)
        return RedirectResponse(f"{settings.public_path}/review/{sid}", status_code=303)

    @app.get("/review/{sid}/clip/{label}")
    def clip(sid: str, label: str):
        tr = _load(sid, "transcript.json")
        sp = {s["label"]: s for s in rv.speakers(tr)}
        if label not in sp:
            raise NotFound(sid)
        return Response(rv.clip_wav(store.path(sid), label, sp[label]["clip_start_ms"],
                                    in_person=bool(tr.get("in_person"))), media_type="audio/wav")

    @app.get("/context", response_class=HTMLResponse)
    def context_page(request: Request):
        """Read-only: what Soniox would be told for these people (repeat ?p=Name)."""
        if context_preview is None:
            raise NotFound("context")
        from .preview import render_preview
        names = [n for n in request.query_params.getlist("p") if n.strip()]
        data = context_preview(names) if (names and context_preview) else None
        return render_preview(data, names=names, people=_people_names_all(), base=settings.public_path)

    def _people_names_all():
        data = people_provider() if people_provider else {}
        return [p["name"] for p in data.get("people", [])]

    @app.get("/sessions/{sid}/audio")
    def audio(sid: str):
        p = store.path(sid) / "derived" / "mixed.flac"
        if not p.exists():
            raise NotFound(sid)
        return FileResponse(p, media_type="audio/flac")

    app.state.settings, app.state.store, app.state.queue = settings, store, queue
    return app
