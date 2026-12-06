"""Web chat for the Reel agent.

Run:  reel-agent-web            (then open http://localhost:8000)
  or: uvicorn reel_agent.web.server:app --port 8000

Each browser tab gets its own session folder under REEL_AGENT_DATA
(default ~/.reel-agent/sessions). Rendering happens on this machine.
"""
from __future__ import annotations

import os
import shutil
from contextlib import asynccontextmanager
import threading
import uuid
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from .. import procs
from ..chat import ReelChat

HERE = Path(__file__).parent
DATA = Path(os.environ.get("REEL_AGENT_DATA", Path.home() / ".reel-agent" / "sessions"))
MAX_UPLOAD_MB = int(os.environ.get("REEL_AGENT_MAX_UPLOAD_MB", "5120"))   # 5 GB per file
CHUNK = 4 * 1024 * 1024
SPARE_DISK = 1024 ** 3        # keep 1 GB free for renders

@asynccontextmanager
async def _lifespan(app):
    yield
    n = procs.stop_all()          # app is quitting: don't leave renders running
    if n:
        print(f"[reel] stopped {n} running render step(s)", flush=True)


app = FastAPI(title="Reel Agent", lifespan=_lifespan)
_sessions: dict[str, ReelChat] = {}
_locks: dict[str, threading.Lock] = {}


def _get(sid: str) -> ReelChat:
    chat = _sessions.get(sid)
    if chat is None:
        raise HTTPException(404, "Session not found. Reload the page to start a new one.")
    return chat


class ChatIn(BaseModel):
    message: str


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (HERE / "index.html").read_text(encoding="utf-8")


@app.post("/api/session")
def new_session() -> dict:
    sid = uuid.uuid4().hex[:12]
    _sessions[sid] = ReelChat(DATA / sid)
    _locks[sid] = threading.Lock()
    return {"session": sid, "mode": _sessions[sid].mode}


def _limit_text() -> str:
    return f"{MAX_UPLOAD_MB / 1024:g} GB" if MAX_UPLOAD_MB >= 1024 else f"{MAX_UPLOAD_MB} MB"


def _check_space(folder: Path, size: int, name: str) -> None:
    if size > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"{name} is larger than {_limit_text()}.")
    free = shutil.disk_usage(folder).free
    if size and free - size < SPARE_DISK:
        raise HTTPException(507, f"Not enough free disk space for {name} "
                                 f"({size / 1024 ** 3:.1f} GB needed, {free / 1024 ** 3:.1f} GB free).")


def _state(chat: ReelChat, added: list) -> dict:
    return {"added": added, "files": chat.files(),
            "music": chat.music.name if chat.music else None,
            "logo": chat.logo.name if chat.logo else None,
            "reference": chat.reference.name if chat.reference else None}


@app.post("/api/session/{sid}/upload")
async def upload(sid: str, files: list[UploadFile] = File(...)) -> dict:
    """Multipart upload of one or more files, copied to disk in pieces (never all in memory)."""
    chat = _get(sid)
    added = []
    for f in files:
        name = f.filename or "file"
        path, kind = chat.upload_target(name)
        _check_space(path.parent, f.size or 0, name)
        part = path.with_name(path.name + ".part")
        written = 0
        with open(part, "wb") as out:
            while chunk := await f.read(CHUNK):
                written += len(chunk)
                if written > MAX_UPLOAD_MB * 1024 * 1024:
                    out.close()
                    part.unlink(missing_ok=True)
                    raise HTTPException(413, f"{name} is larger than {_limit_text()}.")
                out.write(chunk)
        part.replace(path)
        chat.register(path, kind)
        added.append({"name": path.name, "kind": kind})
    return _state(chat, added)


@app.put("/api/session/{sid}/file")
async def upload_stream(sid: str, request: Request, name: str = Query(...)) -> dict:
    """One file as the raw request body, written straight to disk as it arrives (for big videos)."""
    chat = _get(sid)
    path, kind = chat.upload_target(name)
    size = int(request.headers.get("content-length") or 0)
    _check_space(path.parent, size, name)
    part = path.with_name(path.name + ".part")
    written = 0
    try:
        with open(part, "wb") as out:
            async for chunk in request.stream():
                written += len(chunk)
                if written > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(413, f"{name} is larger than {_limit_text()}.")
                out.write(chunk)
    except BaseException:
        part.unlink(missing_ok=True)          # cancelled or too big: don't leave half a file behind
        raise
    if size and written != size:
        part.unlink(missing_ok=True)
        raise HTTPException(400, f"{name} didn't finish uploading. Try again.")
    part.replace(path)
    chat.register(path, kind)
    return _state(chat, [{"name": path.name, "kind": kind}])


@app.get("/api/limits")
def limits() -> dict:
    return {"max_upload_mb": MAX_UPLOAD_MB}


@app.post("/api/session/{sid}/chat")
def chat(sid: str, body: ChatIn) -> dict:
    session = _get(sid)
    lock = _locks[sid]
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "Still working on the last request. One moment.")
    try:
        turn = session.send(body.message)
    finally:
        lock.release()
    out = asdict(turn)
    if turn.video:
        out["video_url"] = f"/api/session/{sid}/video/{turn.video}"
    return out


@app.get("/api/session/{sid}/video/{name}")
def video(sid: str, name: str) -> FileResponse:
    session = _get(sid)
    path = (session.out_dir / name).resolve()
    if path.parent != session.out_dir.resolve() or not path.exists():
        raise HTTPException(404, "Video not found.")
    return FileResponse(path, media_type="video/mp4", filename=name)


@app.get("/api/session/{sid}/thumb/{name}")
def thumb(sid: str, name: str) -> FileResponse:
    session = _get(sid)
    path = (session.media_dir / name).resolve()
    if path.parent != session.media_dir.resolve() or not path.exists():
        raise HTTPException(404)
    return FileResponse(path)


def main() -> None:
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    print(f"Reel Agent: open http://localhost:{port}")
    # Ctrl+C: give requests 2 s, then stop (and stop any render still going)
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=port, timeout_graceful_shutdown=2)
