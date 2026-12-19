"""
File management routes for JARVIS / Liseth with strict path traversal protections.
"""
import base64
import binascii
import csv
import json
import os
import re
import asyncio
import uuid
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.datastructures import UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.document_tools import write_verified as _write_verified
from app.core.auth import (
    extract_token_from_request,
    is_owner_or_creator_authenticated,
    require_auth,
    verify_session_token,
)
from app.core.database import get_db
from app.core.models import UploadedFile

router = APIRouter(prefix="/api", tags=["files"])


def _get_tenant_owner_prefix(request: Request) -> Optional[str]:
    """
    Returns None if caller is host owner / CREATOR (full access),
    or returns '{uid}__' for standard SaaS tenants to isolate their files.
    """
    if is_owner_or_creator_authenticated(request):
        return None
    token = extract_token_from_request(request)
    if token:
        payload = verify_session_token(token)
        if payload and payload.get("type") == "saas_user" and payload.get("uid"):
            return f"{payload['uid']}__"
    raise HTTPException(status_code=403, detail="Se requiere una cuenta o la sesión local del propietario.")

MAX_UPLOAD_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB maximum upload size (DoS protection)
BLOCKED_UPLOAD_EXTENSIONS = {".exe", ".bat", ".cmd", ".vbs", ".scr", ".pif", ".msi"}


def sanitize_filename(filename: str) -> str:
    """Removes path traversal components and unsafe characters."""
    filename = Path(filename.replace("\\", "/")).name
    # Keep alphanumeric, dots, underscores, dashes
    filename = re.sub(r"[^\w\.-]", "_", filename)
    filename = filename.rstrip(". ")
    if not filename or (hasattr(os.path, "isreserved") and os.path.isreserved(filename)):
        return "unnamed_file"
    return filename


def validate_upload_constraints(filename: str, content_len: int) -> None:
    """Enforces maximum upload size and blocks dangerous executable extensions."""
    http_413 = getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413)
    if content_len > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=http_413,
            detail=f"El archivo excede el tamaño máximo permitido ({MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB)."
        )
    ext = Path(filename).suffix.lower()
    if ext in BLOCKED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Extensión de archivo ejecutable no permitida por seguridad ({ext})."
        )


def verify_path_safe(target_path: Path, allowed_root: Path) -> Path:
    """
    Ensures target_path is strictly within allowed_root using resolve() and is_relative_to().
    Prevents path traversal vulnerabilities.
    """
    resolved_root = allowed_root.resolve()
    resolved_target = target_path.resolve()

    if (not resolved_target.is_relative_to(resolved_root)
            or resolved_target == resolved_root or target_path.is_symlink()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Acceso denegado: Intento de evasión de ruta (Path Traversal detectado)."
        )
    return resolved_target


class SaveFileRequest(BaseModel):
    filename: str
    content: str
    overwrite: bool = False


class DocumentCopyRequest(BaseModel):
    filename: str
    folder: str
    action: str
    output: str
    target: str = ""
    replacement: str = ""


@router.post("/documents/copy", dependencies=[Depends(require_auth)])
async def create_document_copy(req: DocumentCopyRequest, request: Request):
    """Read one catalog entry and publish a distinct, verified file in the same account."""
    from app.services.document_tools import process_copy
    from zipfile import BadZipFile
    from lxml.etree import XMLSyntaxError
    from pypdfium2 import PdfiumError
    folders = {"uploads": settings.UPLOADS_DIR, "archivos_creados": settings.ARCHIVOS_CREADOS_DIR}
    root = folders.get(req.folder)
    if not root or not req.filename or Path(req.filename).name != req.filename or req.filename.startswith("."):
        raise HTTPException(400, "Selecciona un archivo del catálogo.")
    tenant = _get_tenant_owner_prefix(request)
    if tenant and not req.filename.startswith(tenant):
        raise HTTPException(403, "Archivo de otra cuenta.")
    candidate = root / req.filename
    if candidate.is_symlink():
        raise HTTPException(403, "No se admiten enlaces.")
    source = verify_path_safe(candidate, root)
    if not source.is_file():
        raise HTTPException(404, "No se encontró el archivo seleccionado.")
    validate_upload_constraints(source.name, source.stat().st_size)
    name = sanitize_filename(req.output)
    if tenant and not name.startswith(tenant):
        name = tenant + name
    if name.startswith(".") or len(name.encode("utf-8")) > 235:
        raise HTTPException(400, "Elige un nombre de salida válido.")
    dest = verify_path_safe(settings.ARCHIVOS_CREADOS_DIR / name, settings.ARCHIVOS_CREADOS_DIR)
    try:
        if dest.exists():
            raise FileExistsError()
        ext, data = await asyncio.to_thread(process_copy, source, req.action, req.target, req.replacement)
        if dest.suffix.lower() != ext:
            raise ValueError(f"La copia debe tener extensión {ext}.")
        validate_upload_constraints(name, len(data))
        await asyncio.to_thread(_write_verified, dest, data)
    except FileExistsError as exc:
        raise HTTPException(409, "Ya existe ese nombre. Elige otro para la copia.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (BadZipFile, OSError, XMLSyntaxError, PdfiumError) as exc:
        raise HTTPException(422, "No se pudo procesar el documento. Comprueba su formato y permisos.") from exc
    return {"ok": True, "filename": name, "path": f"/api/download-file?filename={name}"}


@router.post("/upload")
async def upload_file(
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """
    Uploads a file into uploads/ safely, supporting both JSON base64 and multipart uploads.
    """
    tenant = _get_tenant_owner_prefix(request) or ""
    if "application/json" in request.headers.get("content-type", ""):
        encoded_limit = 4 * ((MAX_UPLOAD_SIZE_BYTES + 2) // 3)
        buffer = bytearray()
        async for block in request.stream():
            if len(buffer) + len(block) > encoded_limit + 8192:
                raise HTTPException(413, detail="El archivo excede el límite permitido.")
            buffer.extend(block)
        try:
            body = json.loads(buffer)
            if not isinstance(body, dict):
                raise ValueError()
            raw_name = body.get("name", "upload.bin")
            file_type = body.get("type", "application/octet-stream")
            encoded = body["data"]
            if not all(isinstance(v, str) for v in (raw_name, file_type, encoded)):
                raise ValueError()
            if encoded.startswith("data:"):
                encoded = encoded.split(",", 1)[1]
            if len(encoded) > encoded_limit:
                raise HTTPException(413, detail="El archivo excede el límite permitido.")
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, KeyError, IndexError, binascii.Error) as exc:
            raise HTTPException(400, detail="Carga JSON o base64 inválida.") from exc
    else:
        async with request.form(max_files=1, max_fields=4) as form:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise HTTPException(400, detail="No se envió ningún archivo.")
            raw_name = file.filename or "upload.bin"
            file_type = file.content_type or "application/octet-stream"
            content = await file.read(MAX_UPLOAD_SIZE_BYTES + 1)

    safe_name = sanitize_filename(raw_name)
    validate_upload_constraints(safe_name, len(content))
    file_id = f"{tenant}{uuid.uuid4()}"
    stored_name = f"{file_id}_{safe_name}"
    if len(stored_name.encode("utf-8")) > 250:
        raise HTTPException(400, detail="El nombre del archivo es demasiado largo.")
    target = verify_path_safe(settings.UPLOADS_DIR / stored_name, settings.UPLOADS_DIR)
    await asyncio.to_thread(_write_verified, target, content)
    uploaded = UploadedFile(
        id=file_id, name=stored_name, original_name=raw_name, size=len(content),
        file_type=file_type, url=f"/api/files/{stored_name}", file_path=str(target),
    )
    try:
        db.add(uploaded)
        await db.commit()
    except Exception:
        await db.rollback()
        target.unlink(missing_ok=True)
        raise
    return {"success": True, "file": {
        "id": file_id, "name": stored_name, "originalName": raw_name,
        "size": len(content), "type": file_type, "url": f"/api/files/{stored_name}",
    }}


@router.get("/files", dependencies=[Depends(require_auth)])
async def list_files(request: Request, db: AsyncSession = Depends(get_db)):
    """
    Lists uploaded files from database, isolated per SaaS tenant (CREATOR sees all).
    """
    tenant_prefix = _get_tenant_owner_prefix(request)
    res = await db.execute(select(UploadedFile))
    files = res.scalars().all()
    if tenant_prefix is not None:
        files = [f for f in files if f.id.startswith(tenant_prefix) or f.name.startswith(tenant_prefix)]
    return {
        "files": [
            {
                "id": f.id,
                "name": f.name,
                "originalName": f.original_name,
                "size": f.size,
                "type": f.file_type,
                "url": f.url,
                "uploadedAt": f.uploaded_at.isoformat() if f.uploaded_at else None,
            }
            for f in files
        ]
    }


@router.get("/files/catalog")
async def get_files_catalog(request: Request):
    """
    Lists catalog of generated and uploaded files for the Dynamic Viewer, isolated per tenant.
    """
    tenant_prefix = _get_tenant_owner_prefix(request)
    items = []
    # 1. Archivos creados (host owner / CREATOR only, or tenant-prefixed)
    if settings.ARCHIVOS_CREADOS_DIR.exists():
        for p in settings.ARCHIVOS_CREADOS_DIR.iterdir():
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".liseth-"):
                if tenant_prefix is not None and not p.name.startswith(tenant_prefix):
                    continue
                try:
                    st = p.stat()
                    items.append({
                        "name": p.name,
                        "folder": "archivos_creados",
                        "path": str(p),
                        "url": f"/api/download-file?filename={p.name}",
                        "size": st.st_size,
                        "extension": p.suffix.lower(),
                        "modified": st.st_mtime,
                    })
                except Exception:
                    continue

    # 2. Uploads
    if settings.UPLOADS_DIR.exists():
        for p in settings.UPLOADS_DIR.iterdir():
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".liseth-"):
                if tenant_prefix is not None and not p.name.startswith(tenant_prefix):
                    continue
                try:
                    st = p.stat()
                    items.append({
                        "name": p.name,
                        "folder": "uploads",
                        "path": str(p),
                        "url": f"/api/files/{p.name}",
                        "size": st.st_size,
                        "extension": p.suffix.lower(),
                        "modified": st.st_mtime,
                    })
                except Exception:
                    continue

    items.sort(key=lambda x: x["modified"], reverse=True)
    return {"ok": True, "files": items}


@router.get("/files/{filename}", dependencies=[Depends(require_auth)])
async def get_uploaded_file(filename: str, request: Request):
    """
    Serves an uploaded file with path traversal check and tenant ownership verification.
    """
    safe_name = sanitize_filename(filename)
    tenant_prefix = _get_tenant_owner_prefix(request)
    if tenant_prefix is not None and not safe_name.startswith(tenant_prefix):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: No tienes permiso para acceder a archivos de otro usuario.",
        )
    target = verify_path_safe(settings.UPLOADS_DIR / safe_name, settings.UPLOADS_DIR)

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado.")

    return FileResponse(target, filename=safe_name, headers={
        "Cache-Control": "private, no-store", "Content-Security-Policy": "sandbox; default-src 'none'",
    })


@router.get("/download-file", dependencies=[Depends(require_auth)])
async def download_created_file(filename: str, request: Request):
    """
    Downloads a generated file from archivos_creados/ safely.
    """
    safe_name = sanitize_filename(filename)
    tenant = _get_tenant_owner_prefix(request)
    if tenant and not safe_name.startswith(tenant):
        raise HTTPException(status_code=403, detail="Archivo de otra cuenta.")
    target = verify_path_safe(settings.ARCHIVOS_CREADOS_DIR / safe_name, settings.ARCHIVOS_CREADOS_DIR)

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Archivo generado no encontrado.")

    return FileResponse(target, filename=safe_name, headers={
        "Cache-Control": "private, no-store", "Content-Security-Policy": "sandbox; default-src 'none'",
    })


@router.post("/save-generated-file", dependencies=[Depends(require_auth)])
async def save_generated_file(req: SaveFileRequest, request: Request):
    """
    Saves an AI-generated file into archivos_creados/ with traversal check.
    """
    safe_name = sanitize_filename(req.filename)
    tenant = _get_tenant_owner_prefix(request)
    if tenant and not safe_name.startswith(tenant):
        safe_name = tenant + safe_name
    from app.services.document_writer import render_document
    validate_upload_constraints(safe_name, len(req.content.encode("utf-8")))
    if len(safe_name.encode("utf-8")) > 250:
        raise HTTPException(400, detail="El nombre del archivo es demasiado largo.")
    target = verify_path_safe(settings.ARCHIVOS_CREADOS_DIR / safe_name, settings.ARCHIVOS_CREADOS_DIR)

    try:
        content = await asyncio.to_thread(render_document, safe_name, req.content)
        validate_upload_constraints(safe_name, len(content))
        await asyncio.to_thread(_write_verified, target, content, req.overwrite)
    except FileExistsError as exc:
        raise HTTPException(409, "Ya existe. Elige otro nombre o confirma el reemplazo.") from exc
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, str(exc)) from exc

    return {
        "success": True,
        "filename": safe_name,
        "path": f"/api/download-file?filename={safe_name}",
        "message": f"Archivo '{safe_name}' guardado correctamente."
    }


