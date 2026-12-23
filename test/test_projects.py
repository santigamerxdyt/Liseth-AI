"""Owner-only projects, bounded inspection, approval and extension contracts."""
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

BASE = "/api/suite/work"


@pytest.fixture
def owner(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FREE_ACCESS", True)
    monkeypatch.setattr(settings, "BACKGROUND_ENABLED", False)
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "internal")
    settings.DATA_DIR.mkdir()
    monkeypatch.setattr(settings, "ARCHIVOS_CREADOS_DIR", tmp_path / "docs")
    settings.ARCHIVOS_CREADOS_DIR.mkdir()
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5001)) as c:
        yield c


def test_project_workflow(owner, monkeypatch):
    from app.services.brain_router import brain_router
    root = settings.ARCHIVOS_CREADOS_DIR
    (root / "module.py").write_text("x=1")
    (root / "caller.py").write_text("import module")
    (root / "notes.md").write_text("TODO: revisar")
    (root / ".env").write_text("qa")
    spec = {"name": "Mesa", "root": str(root), "goals": ["Publicar boletín"],
            "tasks": [{"title": "Revisar"}, {"title": "Enviar", "after": ["Revisar"]}]}
    assert owner.put(BASE+"/projects", json=spec).json()["nextActions"] == ["Revisar"]
    assert owner.put(BASE+"/projects", json=spec).status_code == 409
    url = BASE + "/projects/Mesa"
    steps = dict(steps=["scan", "review", "report"], revision=1, condition="changed")
    assert owner.post(url+"/runs", json=steps).json()["status"] == "simulation"
    assert owner.get(url).json()["report"]["files"] == 0
    steps.update(simulate=False)
    pending = owner.post(url+"/runs", json=steps).json()
    assert pending["status"] == "pending"
    resolve = url + "/runs/" + pending["id"]
    assert owner.post(resolve+"/cancel").json()["status"] == "cancelled"
    assert owner.post(resolve+"/approve").status_code == 409
    pending = owner.post(url+"/runs", json=steps).json()
    resolve = url + "/runs/" + pending["id"]
    first = owner.post(resolve+"/approve").json()
    assert first["results"]["scan"]["files"] == 3
    assert first["results"]["review"]["blocked"] == ["Enviar"]
    assert first["results"]["report"]["dependencies"] == ["module"]
    assert owner.post(resolve+"/approve").status_code == 409
    steps.update(approval=False)
    same = owner.post(url+"/runs", json=steps).json()
    assert same["status"] == "condition_not_met" and same["results"]["scan"]["bytesRead"] == 0
    (root / "module.py").write_text("def broken(:")
    changed = owner.post(url+"/runs", json=steps).json()["results"]["scan"]
    assert changed["invalid"] == ["module.py"] and changed["reused"] == 2
    assert changed["affected"] == ["caller.py"]
    (root / "module.py").unlink()
    assert owner.post(url+"/runs", json=steps).json()["results"]["scan"]["deleted"] == ["module.py"]
    delayed = owner.post(url+"/runs", json={**steps, "delaySeconds": 3600}).json()
    assert owner.post(url+"/runs/"+delayed["id"]+"/approve").status_code == 409
    stale = owner.post(url+"/runs", json={**steps, "approval": True}).json()
    assert owner.put(BASE+"/projects", json={**spec, "revision": 1}).status_code == 200
    assert owner.post(url+"/runs/"+stale["id"]+"/approve").status_code == 409
    assert owner.get(url).json()["history"]
    prompts = []

    async def capture(**kw):
        prompts.append(kw["system_prompt"])
        return {"text": "Revisar", "brain": "fixture"}

    monkeypatch.setattr(brain_router, "generate_response", capture)
    for project in ("Mesa", "Distinto"):
        answer = owner.post("/api/brain/chat", json={"project": project, "prompt": "continúa"}).json()
        assert answer["context"]["project"] == project and answer["runId"]
    assert "Publicar boletín" in prompts[0] and "Publicar boletín" not in prompts[1]
    from app.services.personality import personality_manager
    monkeypatch.setattr(personality_manager.current, "active_project", "Mesa")
    direct = owner.post("/api/brain/chat", json={"project":None,"prompt":"continúa"}).json()
    assert direct["context"]["project"] is None and "Publicar boletín" not in prompts[-1]
    assert not any("Publicar" in str(m) for m in owner.get(BASE).json()["observations"])


def test_project_contracts(owner, tmp_path):
    assert owner.put(BASE+"/projects", json={"name":"X", "root": str(tmp_path)}).status_code == 403
    assert owner.put(BASE+"/projects", json={"name":"X", "tasks":[{"title":"x","after":["x"]}]}).status_code == 422
    assert owner.put(BASE+"/projects", json={"name":"X"}).status_code == 200
    url = BASE+"/projects/X/runs"
    post = lambda steps: owner.post(url, json={"steps":steps, "revision":1})
    ext = dict(id="resumen", version=1, description="Informe local", origin="QA", license="prueba", operation="report")
    assert owner.put(BASE+"/skills", json={**ext, "script":"x"}).status_code == 422
    assert owner.put(BASE+"/skills", json={**ext, "dependencies":["resumen"]}).status_code == 409
    assert owner.put(BASE+"/skills", json=ext).status_code == 200
    assert post(["resumen"]).status_code == 409
    assert owner.put(BASE+"/skills", json=ext).status_code == 409
    assert owner.put(BASE+"/skills", json={**ext, "version":2, "enabled":True}).status_code == 200
    assert post(["resumen"]).status_code == 200
    assert post(["resumen","report"]).status_code == 409
    assert owner.post(BASE+"/evaluations").json()["failed"] == 0


def test_qwen_compact_prompt_requires_independent_question(owner, monkeypatch):
    from app.services.brain_router import brain_router
    requests = []

    async def capture(**kwargs):
        requests.append(kwargs)
        return {"brain":"fixture", "text":"7"}

    monkeypatch.setattr(brain_router, "generate_response", capture)
    message = "Python. ¿Qué imprime print(max([2, 7]))? Responde solo con el número."
    for fields in ({"project":None}, {"project":"Notas"}, {"systemInstruction":"Prefiero ejemplos."}):
        assert owner.post("/api/brain/chat", json={"prompt":message, **fields}).json()["ok"]
    assert [r["standalone_local"] for r in requests] == [True, False, False]
    assert "Prefiero ejemplos." in requests[-1]["system_prompt"]


def test_project_key_scope(owner):
    from app.services.projects import store
    url = "/api/v1/project-report"
    for name in ("Uno", "Dos"):
        tasks = [{"title":"Confidencial"}] if name == "Uno" else []
        assert owner.put(BASE+"/projects", json={"name": name, "tasks":tasks}).is_success
    assert owner.get(url).status_code == 401
    assert owner.get(url, headers={"X-Liseth-Key":"x"*43}).status_code == 401
    grant = owner.post(BASE+"/keys", json={"project":"Uno","quota":1}).json()
    headers = {"X-Liseth-Key":grant["key"]}
    result = owner.get(url+"?project=Dos", headers=headers)
    assert result.json()["ready"] == 1 and "Confidencial" not in result.text
    assert result.headers["cache-control"] == "no-store"
    assert owner.get(url, headers=headers).status_code == 429
    assert grant["key"] not in owner.get(BASE+"/keys").text
    grant = owner.post(BASE+"/keys", json={"project":"Dos"}).json()
    headers = {"X-Liseth-Key":grant["key"]}
    assert owner.get(url, headers=headers).json()["tasks"] == 0
    assert owner.delete(BASE+"/keys/"+grant["id"]).is_success
    assert owner.get(url, headers=headers).status_code == 401
    grant = owner.post(BASE+"/keys", json={"project":"Uno"}).json()
    with store() as db:
        db.execute("UPDATE report_keys SET expires=0")
    assert owner.get(url, headers={"X-Liseth-Key":grant["key"]}).status_code == 401


def test_project_failure_rolls_back_index(owner, monkeypatch):
    from app.services import workflows
    root = settings.ARCHIVOS_CREADOS_DIR
    (root/"memo.txt").write_text("tarea")
    assert owner.put(BASE+"/projects", json={"name":"Caso", "root":str(root)}).is_success

    def fail(*args):
        raise OSError("no publicar detalles")

    monkeypatch.setattr(workflows, "project_report", fail)
    url = BASE+"/projects/Caso"
    result = owner.post(url+"/runs", json={"steps":["scan","report"], "revision":1,
                                         "simulate":False,"approval":False}).json()
    assert result["status"] == "failed" and result["failedStep"] == "report"
    assert "detalles" not in str(result)
    assert owner.get(url).json()["report"]["files"] == 0
    metrics = owner.get("/api/system/diagnostics").json()
    assert metrics["workflows"]["failed"] == 1
    assert "p95Ms" in metrics["intelligence"] and metrics["diskFreeGiB"] >= 0


def test_project_recovery(owner, tmp_path):
    from contextlib import closing
    import sqlite3
    from tools.project_recovery import transfer
    assert owner.put(BASE+"/projects", json={"name":"Recuperar"}).is_success
    assert owner.post(BASE+"/keys", json={"project":"Recuperar"}).is_success
    url = BASE + "/projects/Recuperar/runs"
    assert owner.post(url, json={"revision":1,"steps":["report"],"simulate":False}).is_success
    source = settings.DATA_DIR / "projects.sqlite3"
    snapshot = tmp_path / "snapshot.sqlite3"
    dest = tmp_path / "restored.sqlite3"
    item = transfer(source, snapshot)
    assert item["projects"] == 1
    with pytest.raises(FileExistsError):
        transfer(source, snapshot)
    with pytest.raises(ValueError):
        transfer(snapshot, dest, "0"*64)
    assert not dest.exists()
    assert transfer(snapshot, dest, item["sha256"])["integrity"] == "ok"
    with closing(sqlite3.connect(dest)) as db:
        assert db.execute("SELECT count(*) FROM report_keys").fetchone()[0] == 0
        assert db.execute("SELECT revision FROM projects").fetchone()[0] == 2
        assert db.execute("SELECT status FROM runs").fetchone()[0] == "cancelled"
    assert owner.get(BASE+"/projects/Recuperar").json()["project"]["revision"] == 1
    assert owner.get(BASE+"/keys").json()[0]["revoked"] == 0
