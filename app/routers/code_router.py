"""
Software Engineering & Code Analyzer API Router for Liseth.
Prefix: /api/code
"""
from __future__ import annotations

import asyncio
from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.code_analyzer import code_analyzer

router = APIRouter(prefix="/api/code", tags=["code"])


class SyntaxCheckRequest(BaseModel):
    file_path: str = Field(..., min_length=1, max_length=500)


class TracebackAnalyzeRequest(BaseModel):
    traceback: str = Field(..., min_length=1, max_length=20000)


class ControlledEditRequest(BaseModel):
    file_path: str = Field(..., min_length=1, max_length=500)
    target: str = Field(..., min_length=1, max_length=20000)
    replacement: str = Field(..., max_length=20000)
    create_backup: bool = True


class RunTestsRequest(BaseModel):
    target_path: Optional[str] = None
    timeout: int = Field(default=45, ge=5, le=120)


@router.get("/architecture")
async def get_architecture_overview(target_dir: Optional[str] = None):
    try:
        return await asyncio.to_thread(code_analyzer.inspect_architecture, target_dir)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/check-syntax")
async def check_file_syntax(req: SyntaxCheckRequest):
    try:
        return await asyncio.to_thread(code_analyzer.check_syntax, req.file_path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/analyze-traceback")
async def analyze_error_traceback(req: TracebackAnalyzeRequest):
    return await asyncio.to_thread(code_analyzer.analyze_traceback, req.traceback)


@router.post("/apply-edit")
async def apply_surgical_edit(req: ControlledEditRequest):
    try:
        return await asyncio.to_thread(
            code_analyzer.apply_controlled_edit,
            req.file_path,
            req.target,
            req.replacement,
            req.create_backup,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/run-tests")
async def execute_code_tests(req: RunTestsRequest):
    try:
        return await asyncio.to_thread(code_analyzer.run_tests, req.target_path, req.timeout)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
