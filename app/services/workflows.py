"""Finite local workflows over declarative, versioned project operations."""
import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from pydantic import Field, StrictBool

from app.services.projects import StrictInput, event, get_project, now, project_report, scan

OPERATIONS = {
    "scan": ("file", "folder.read", "Identificar cambios y dependencias"),
    "report": ("task_manager", "project.read", "Preparar informe y próximas acciones"),
    "review": ("supervisor", "project.read", "Detectar bloqueos de tareas"),
}


class Skill(StrictInput):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,40}$")
    version: int = Field(ge=1, le=10000)
    protocol: Literal[1] = 1
    description: str = Field(min_length=3, max_length=180)
    origin: str = Field(min_length=1, max_length=128)
    license: str = Field(min_length=1, max_length=64)
    operation: Literal["scan", "report", "review"]
    dependencies: list[str] = Field(default_factory=list, max_length=8)
    enabled: StrictBool = False


def catalog(db):
    skills = {k: dict(id=k, version=1, protocol=1, description=v[2], origin="Liseth", license="local",
                      operation=k, enabled=True, dependencies=[], builtin=True) for k, v in OPERATIONS.items()}
    for row in db.execute("SELECT body FROM extensions"):
        ext = Skill.model_validate_json(row[0]).model_dump()
        skills[ext["id"]] = dict(ext, builtin=False)
    for item in skills.values():
        agent, permission, _ = OPERATIONS[item["operation"]]
        item.update(agent=agent, permissions=[permission], input="project@1", output=item["operation"]+"@1",
                    tests=["test_project_workflow"], status="active" if item["enabled"] else "disabled")
    return skills


def register(db, skill):
    db.execute("BEGIN IMMEDIATE")
    skills = catalog(db)
    old = skills.get(skill.id)
    if skill.id in OPERATIONS or (old and skill.version <= old["version"]):
        raise ValueError("Conflicto de identificador o versión.")
    if not old and len(skills) >= 64:
        raise ValueError("Registro completo.")
    skills[skill.id] = skill.model_dump()

    def check(key, visiting, visited):
        if key not in skills or key in visiting:
            raise ValueError("Dependencia desconocida o circular.")
        if key in visited:
            return
        for dep in skills[key]["dependencies"]:
            check(dep, visiting | {key}, visited)
            if skills[key]["enabled"] and not skills[dep]["enabled"]:
                raise ValueError("Dependencia desactivada.")
        visited.add(key)

    visited = set()
    for key in skills:
        check(key, set(), visited)
    db.execute("INSERT OR REPLACE INTO extensions VALUES(?,?)", (skill.id, skill.model_dump_json()))
    event(db, None, "skill", f"{skill.id}@{skill.version}")
    return catalog(db)[skill.id]


class Flow(StrictInput):
    revision: int = Field(ge=1)
    steps: list[str] = Field(min_length=1, max_length=5)
    condition: Literal["always", "changed", "issues"] = "always"
    simulate: StrictBool = True
    approval: StrictBool = True
    delaySeconds: int = Field(0, ge=0, le=86400)


def plan(db, spec):
    skills = catalog(db)
    steps = []
    for key in spec.steps:
        item = skills.get(key)
        if not item or not item["enabled"]:
            raise ValueError("Skill ausente o desactivada.")
        steps.append({k: item[k] for k in ("id", "operation", "agent", "version", "permissions")})
    ops = [s["operation"] for s in steps]
    if len(ops) != len(set(ops)) or ("scan" in ops and ops[0] != "scan"):
        raise ValueError("Las operaciones no se repiten. El análisis va primero.")
    if spec.condition != "always" and (ops[0] != "scan" or len(ops) == 1):
        raise ValueError("La condición necesita análisis y un paso posterior.")
    return steps


def execute(db, state, spec, run):
    results = {}
    db.execute("SAVEPOINT workflow")
    try:
        for step in run["plan"]:
            op = step["operation"]
            if op == "scan":
                result = scan(db, state)
                results[op] = result
                changed = bool(result["changed"] or result["deleted"])
                issues = bool(result["invalid"] or result["todos"])
                if (spec.condition == "changed" and not changed) or (spec.condition == "issues" and not issues):
                    run.update(status="condition_not_met", results=results)
                    return
            elif op == "review":
                result = {"blocked": [t["title"] for t in state["tasks"] if t["status"] != "done"
                                      and t["title"] not in state["nextActions"]], "issues": state["issues"]}
            else:
                result = project_report(db, state)
            results[op] = result
        run.update(status="completed", results=results)
    except (OSError, ValueError, RecursionError) as exc:
        db.execute("ROLLBACK TO workflow")
        run.update(status="failed", error=type(exc).__name__, failedStep=op)
    finally:
        db.execute("RELEASE workflow")


def workflow(db, name, spec=None, run_id=None, action=None):
    db.execute("BEGIN IMMEDIATE")
    state = get_project(db, name)
    if not state:
        raise ValueError("Proyecto inexistente.")
    if run_id:
        row = db.execute("SELECT body FROM runs WHERE id=? AND project=?", (run_id, name)).fetchone()
        if not row:
            raise ValueError("Ejecución inexistente.")
        run = json.loads(row[0])
        if run["status"] != "pending":
            raise ValueError("Ejecución cerrada.")
        spec = Flow.model_validate(run["spec"])
        if action == "cancel":
            run["status"] = "cancelled"
        elif action != "approve" or run["availableAt"] > now() or run["plan"] != plan(db, spec):
            raise ValueError("El plazo no se cumplió o cambió el plan.")
    else:
        steps = plan(db, spec)
        available = datetime.now(timezone.utc) + timedelta(seconds=spec.delaySeconds)
        run = dict(id=uuid4().hex, project=name, spec=spec.model_dump(), plan=steps, created=now(),
                   availableAt=available.isoformat(timespec="milliseconds"), status="pending")
        if spec.simulate:
            run["status"] = "simulation"
    if run["status"] != "cancelled":
        if state["revision"] != spec.revision or state["status"] != "active":
            raise ValueError("Proyecto inactivo o modificado. Prepara otro plan.")
        if any(s["operation"] == "scan" for s in run["plan"]) and not state["root"]:
            raise ValueError("Este plan requiere una carpeta autorizada.")
        if run["status"] == "pending" and (run_id or not (spec.approval or spec.delaySeconds)):
            execute(db, state, spec, run)
    run["updated"] = now()
    db.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?)",
               (run["id"], name, run["status"], json.dumps(run), run["updated"]))
    event(db, name, run["status"], run["id"])
    return run
