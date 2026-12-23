"""Project and extension controls are behind the existing suite owner guard."""
from contextlib import contextmanager
import hashlib
import json
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import APIKeyHeader
from pydantic import Field

from app.services.evaluation import evaluate_agents
from app.services.intelligence import observations
from app.services.projects import NAME, Project, StrictInput, event, get_project, project_report, save_project, store
from app.services.workflows import Flow, Skill, catalog, register, workflow

router = APIRouter(prefix="/api/suite/work", tags=["projects"])
public = APIRouter(prefix="/api/v1", tags=["read-only reports"])
report_key = APIKeyHeader(name="X-Liseth-Key", auto_error=False)


@contextmanager
def session():
    try:
        with store() as db:
            yield db
    except PermissionError:
        raise HTTPException(403, "Carpeta fuera de los espacios habilitados.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("")
def overview():
    with session() as db:
        return dict(projects=[dict(r) for r in db.execute(
            "SELECT name,revision,updated FROM projects ORDER BY updated DESC LIMIT 200")],
            skills=list(catalog(db).values()), observations=observations.recent())


@router.put("/projects")
def save(value: Project):
    with session() as db:
        return save_project(db, value)


@router.get("/projects/{name}")
def project(name: str):
    with session() as db:
        state = get_project(db, name)
        if not state:
            raise HTTPException(404, "Proyecto no encontrado.")
        runs = db.execute("SELECT body FROM runs WHERE project=? ORDER BY updated DESC LIMIT 10", (name,))
        events = db.execute("SELECT * FROM events WHERE project=? ORDER BY id DESC LIMIT 30", (name,))
        pending = db.execute("SELECT body FROM runs WHERE project=? AND status='pending' ORDER BY updated LIMIT 30", (name,))
        return dict(project=state, report=project_report(db, state), runs=[json.loads(r[0]) for r in runs],
                    pending=[json.loads(r[0]) for r in pending],
                    history=[dict(r) for r in events])


@router.put("/skills")
def install(skill: Skill):
    with session() as db:
        return register(db, skill)


@router.post("/projects/{name}/runs")
def prepare(name: str, spec: Flow):
    with session() as db:
        return workflow(db, name, spec)


@router.post("/projects/{name}/runs/{run_id}/{action}")
def resolve(name: str, run_id: str, action: Literal["approve", "cancel"]):
    with session() as db:
        return workflow(db, name, run_id=run_id, action=action)


@router.post("/evaluations")
def evaluate():
    return evaluate_agents()


class Grant(StrictInput):
    project: str = Field(pattern=NAME)
    quota: int = Field(default=100, ge=1, le=10000)
    hours: int = Field(default=24, ge=1, le=720)


def local(request: Request):
    if not request.client or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(403, "Se requiere conexión local directa.")


@router.post("/keys", dependencies=[Depends(local)])
def issue(value: Grant, response: Response):
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        if not get_project(db, value.project):
            raise HTTPException(404, "Proyecto inexistente.")
        token = secrets.token_urlsafe(32)
        ident = secrets.token_hex(12)
        expires = int(time.time()) + value.hours * 3600
        db.execute("INSERT INTO report_keys(id,digest,project,expires,quota) VALUES(?,?,?,?,?)",
                   (ident, hashlib.sha256(token.encode()).hexdigest(), value.project, expires, value.quota))
        event(db, value.project, "key_issued", ident)
        response.headers["Cache-Control"] = "no-store"
        return dict(id=ident, key=token, expires=expires, scope="project.report:read", quota=value.quota)


@router.get("/keys", dependencies=[Depends(local)])
def grants():
    with session() as db:
        return [dict(r) for r in db.execute("SELECT id,project,expires,quota,used,revoked FROM report_keys")]


@router.delete("/keys/{ident}", dependencies=[Depends(local)])
def revoke(ident: str):
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT project FROM report_keys WHERE id=?", (ident,)).fetchone()
        if not row:
            raise HTTPException(404, "Identificador desconocido.")
        db.execute("UPDATE report_keys SET revoked=1 WHERE id=?", (ident,))
        event(db, row[0], "key_revoked", ident)
        return {"revoked": True}


@public.get("/project-report", dependencies=[Depends(local)])
def report(response: Response, key: str | None = Depends(report_key)):
    if not key or len(key) != 43:
        raise HTTPException(401, "Clave inválida.")
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        row = db.execute("SELECT * FROM report_keys WHERE digest=? AND revoked=0 AND expires>?",
                         (hashlib.sha256(key.encode()).hexdigest(), now)).fetchone()
        if not row:
            raise HTTPException(401, "Clave inválida.")
        minute = now // 60
        hits = row["hits"] if row["minute"] == minute else 0
        if row["used"] >= row["quota"] or hits >= 10:
            raise HTTPException(429, "Cuota o límite de frecuencia alcanzado.")
        state = get_project(db, row["project"])
        if state is None:
            raise HTTPException(404, "Proyecto no disponible.")
        stats = project_report(db, state)
        db.execute("UPDATE report_keys SET used=used+1,minute=?,hits=? WHERE id=?", (minute, hits+1, row["id"]))
        event(db, row["project"], "report_read", row["id"])
        response.headers["Cache-Control"] = "no-store"
        return dict(version=1, revision=state["revision"], status=state["status"], files=stats["files"],
                    invalid=len(stats["invalid"]), tasks=len(state["tasks"]), ready=len(state["nextActions"]),
                    remaining=row["quota"]-row["used"]-1)
