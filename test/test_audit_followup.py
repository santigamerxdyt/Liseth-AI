"""Integration checks for gaps identified by the Liseth audit."""
import ast
import io
import os
from pathlib import Path
import socket
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


@pytest.fixture
def host(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FREE_ACCESS", True)
    monkeypatch.setattr(settings, "BACKGROUND_ENABLED", False)
    monkeypatch.setattr(settings, "ARCHIVOS_CREADOS_DIR", tmp_path)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5123)) as client:
        yield client


@pytest.mark.parametrize("ext", ["docx", "pptx"])
def test_copy_preserves_layout_and_original(host, tmp_path, ext):
    from docx import Document
    from pptx import Presentation
    from pptx.util import Inches
    original = tmp_path / ("informe." + ext)
    if ext == "docx":
        doc = Document()
        doc.sections[0].header.paragraphs[0].text = "Encabezado de prueba"
        p = doc.add_table(1, 1).cell(0, 0).paragraphs[0]
        p.add_run("saldo ").bold = True
        p.add_run("original").italic = True
        part = "word/document.xml"
    else:
        doc = Presentation()
        slide = doc.slides.add_slide(doc.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
        p = box.text_frame.paragraphs[0]
        run = p.add_run()
        run.text = "saldo "
        run.font.bold = True
        p.add_run().text = "original"
        part = "ppt/slides/slide1.xml"
    doc.save(original)
    before = original.read_bytes()
    req = dict(folder="archivos_creados", filename=original.name, action="replace_text",
               target="saldo original", replacement="saldo aprobado", output="copia." + ext)
    response = host.post("/api/documents/copy", json=req)
    assert response.status_code == 200, response.text
    result = host.get(response.json()["path"]).content
    assert original.read_bytes() == before
    with ZipFile(original) as a, ZipFile(io.BytesIO(result)) as b:
        assert a.namelist() == b.namelist()
        assert [name for name in a.namelist() if a.read(name) != b.read(name)] == [part]
    if ext == "docx":
        p = Document(io.BytesIO(result)).tables[0].cell(0, 0).paragraphs[0]
        assert p.runs[0].bold and p.runs[1].italic
    else:
        shape = Presentation(io.BytesIO(result)).slides[0].shapes[0]
        assert shape.top == Inches(2)
        p = shape.text_frame.paragraphs[0]
        assert p.runs[0].font.bold
    assert p.text == "saldo aprobado"
    assert host.post("/api/documents/copy", json=req).status_code == 409
    req.update(target="ausente", output="otra." + ext)
    assert host.post("/api/documents/copy", json=req).status_code == 422
    assert not (tmp_path / req["output"]).exists()
    req["filename"] = "../informe." + ext
    assert host.post("/api/documents/copy", json=req).status_code == 400


@pytest.mark.skipif(os.name != "nt", reason="OCR de Windows")
def test_scan_and_text_layer_in_one_pdf(host, tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    image = Image.new("RGB", (1200, 220), "white")
    ImageDraw.Draw(image).text((45, 42), "Proyecto Liseth 2026", fill="black",
                               font=ImageFont.truetype("arial.ttf", 76))
    pdf = Canvas(str(tmp_path / "mixto.pdf"))
    pdf.drawString(40, 600, "Pagina digital")
    pdf.showPage()
    pdf.drawImage(ImageReader(image), 25, 550, width=540, height=99)
    pdf.save()
    request = dict(folder="archivos_creados", filename="mixto.pdf", action="extract_text", output="mixto.txt")
    response = host.post("/api/documents/copy", json=request)
    assert response.status_code == 200, response.text
    text = host.get(response.json()["path"]).content.decode("utf-8")
    assert text.index("Pagina digital") < text.index("Proyecto") < text.index("2026")


@pytest.mark.parametrize("ext,source", [
    ("js", "const x = ;"), ("jsx", "const node = <div>ok</div;"),
    ("ts", "let n: number = ;"), ("tsx", "const el = <h1>{}</h1;"),
    ("html", "<html><body><div></span></body></html>"), ("css", ".message { color: red;"),
])
def test_parser_detects_invalid_web_source(tmp_path, host, ext, source):
    path = tmp_path / ("check." + ext)
    path.write_text(source, encoding="utf-8")
    res = host.post("/api/code/check-syntax", json={"file_path": str(path)}).json()
    assert not res["ok"] and res["issues"][0]["line"] >= 1


def test_analyzer_never_runs_source_or_publishes_invalid_patch(tmp_path, host):
    from app.services.code_analyzer import CodeAnalyzerService
    service = CodeAnalyzerService(backup_dir=tmp_path / "copies")
    path = tmp_path / "check.py"
    original = b"\xef\xbb\xbfdef foo():\r\n    return not_defined\r\n"
    path.write_bytes(original)
    result = service.check_syntax(str(path))
    assert result["ok"] and "not_defined" in result["issues"][0]["message"]
    assert not (tmp_path / "__pycache__").exists()
    assert not service.apply_controlled_edit(str(path), "not_defined", "3 +")["applied"]
    assert path.read_bytes() == original
    assert service.apply_controlled_edit(str(path), "not_defined", "3")["applied"]
    assert path.read_bytes() == original.replace(b"not_defined", b"3")


@pytest.mark.asyncio
async def test_document_tool_approval_denial_and_failure(monkeypatch, tmp_path):
    from docx import Document
    from app.services.action_dispatcher import action_dispatcher
    from app.services.audit_manager import audit_manager
    monkeypatch.setattr(settings, "ARCHIVOS_CREADOS_DIR", tmp_path)
    doc = Document()
    doc.add_paragraph("Hola")
    src, dest = tmp_path / "ejemplo.docx", tmp_path / "ejemplo_editado.docx"
    doc.save(src)
    args = dict(file_path=str(src), action="replace_text", target="Hola", replacement="Adiós")
    for allow, expected in [(False, "rejected"), (True, "executed"), (True, "failed")]:
        pending = await action_dispatcher.request_tool("file_processor", args)
        assert pending["requiresConfirmation"] and pending["permissionLevel"] == "write"
        result = await audit_manager.resolve_confirmation(pending["confirmation"]["id"], allow)
        assert result["status"] == expected
        assert dest.exists() == allow
    assert Document(dest).paragraphs[0].text == "Adiós"
    assert Document(src).paragraphs[0].text == "Hola"


def test_registry_and_catalog_are_resolvable():
    from app.services.action_dispatcher import SYSTEM_TOOL_DECLARATIONS, _SYNC_TOOL_REGISTRY
    names = [tool["name"] for tool in SYSTEM_TOOL_DECLARATIONS]
    assert len(names) == len(set(names))
    srv = (settings.BASE_DIR / "app/services/action_dispatcher.py").read_text(encoding="utf8")
    dispatcher = next(node for node in ast.walk(ast.parse(srv))
                      if isinstance(node, ast.AsyncFunctionDef) and node.name == "execute_tool")
    handled = {n.value for n in ast.walk(dispatcher) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert set(names) <= _SYNC_TOOL_REGISTRY.keys() | handled
    for mod, fn in set(_SYNC_TOOL_REGISTRY.values()):
        tree = ast.parse((settings.BASE_DIR / (mod.replace(".", "/") + ".py")).read_text(encoding="utf-8-sig"))
        assert any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn for n in tree.body)


def test_youtube_transcript_and_proactive_context(monkeypatch):
    from app.actions import youtube_video
    from app.actions.proactive import ProactiveEngine
    api = Mock()
    api.return_value.list.return_value.find_manually_created_transcript.return_value.fetch.return_value = [
        SimpleNamespace(text="Prueba"), SimpleNamespace(text="local")]
    monkeypatch.setattr(youtube_video, "YouTubeTranscriptApi", api)
    assert youtube_video._get_transcript("video-qa") == "Prueba local"
    assert "Current time" in ProactiveEngine().build_prompt({})


@pytest.mark.asyncio
async def test_provider_auth_failure_waits_only_for_failed_key(monkeypatch):
    from app.services.brain_router import BrainRouter
    router = BrainRouter()
    router.forced_brain = "groq"
    provider = AsyncMock(side_effect=RuntimeError("HTTP 401"))
    monkeypatch.setattr(router, "call_groq", provider)
    for i, key in enumerate(("bad", "bad", "new")):
        await router.generate_response(prompt=f"Frase sintética {i}", api_key_groq=key, allow_host_tools=False)
    assert provider.await_count == 2


def test_python_and_node_serve_one_frontend(host):
    root = settings.BASE_DIR
    if not root.name.startswith("liseth-verificacion-") or not (root / "server.js").exists():
        pytest.skip("Usar verify_local.py --extended con datos desechables.")
    content = (root / "index.html").read_bytes()
    paths = ["/", "/index.html", "/jarvis.html", "/static/index.html"]
    for path in paths:
        assert host.get(path).content == content
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, PORT=str(port), LOCAL_ONLY="true")
    process = subprocess.Popen(["node", "server.js"], cwd=root, env=env, stdout=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=4) as client:
            deadline = time.monotonic() + 10
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    client.get("/")
                    break
                except httpx.ConnectError:
                    time.sleep(.1)
            assert process.poll() is None
            for path in paths:
                response = client.get(path)
                assert response.status_code == 200 and response.content == content
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)
