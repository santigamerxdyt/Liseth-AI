"""Bounded local OCR and document edits that leave the source intact."""
import asyncio
import io
import hashlib
import tempfile
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import zipfile

from lxml import etree

_PDF_LOCK = threading.Lock()  # PDFium calls must not overlap, even for different PDFs.


async def _windows_ocr(content):
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import InMemoryRandomAccessStream, DataWriter
    engine = OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        raise ValueError("No hay un idioma de OCR instalado en Windows.")
    with InMemoryRandomAccessStream() as stream:
        with DataWriter(stream) as writer:
            writer.write_bytes(content)
            await writer.store_async()
            writer.detach_stream()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        with await decoder.get_software_bitmap_async() as bitmap:
            result = await engine.recognize_async(bitmap)
            return "\n".join(line.text for line in result.lines)


def image_text(image):
    if image.width * image.height > 25_000_000:
        raise ValueError("La imagen supera los 25 megapíxeles.")
    image.thumbnail((3200, 3200))
    data = io.BytesIO()
    image.convert("RGB").save(data, format="PNG")
    try:
        if os.name == "nt":
            async def read():
                return await asyncio.wait_for(_windows_ocr(data.getvalue()), timeout=20)
            return asyncio.run(read()).strip()
        proc = subprocess.run(["tesseract", "stdin", "stdout", "-l", "spa"],
                              input=data.getvalue(), capture_output=True, timeout=20)
    except (ImportError, OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("El reconocimiento local de texto no está disponible o tardó demasiado.") from exc
    if proc.returncode:
        raise ValueError("Falló el OCR local. Comprueba el idioma instalado y los permisos.")
    return proc.stdout.decode("utf-8-sig", errors="replace").strip()


def extract_local(path: Path) -> str:
    """Keep digital text and use OCR only for pages which have no text layer."""
    from PIL import Image, ImageOps
    if path.stat().st_size > 25 * 1024 * 1024:
        raise ValueError("El archivo supera los 25 MB.")
    if path.suffix.lower() in {".doc", ".ppt", ".xls"}:
        try:
            result = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("legacy_reader.py")), str(path.resolve())],
                capture_output=True, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.decode("utf-8")
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise ValueError("No se pudo leer el formato Office antiguo con los filtros locales de Windows.")
    if path.suffix.lower() != ".pdf":
        with Image.open(path) as image:
            if image.width * image.height > 25_000_000:
                raise ValueError("La imagen supera los 25 megapíxeles.")
            return image_text(ImageOps.exif_transpose(image))
    import pypdfium2 as pdfium
    pages = []
    scanned = 0
    with _PDF_LOCK, pdfium.PdfDocument(path) as doc:
        if len(doc) > 250:
            raise ValueError("Divide el PDF en archivos de hasta 250 páginas.")
        for index in range(len(doc)):
            page = doc[index]
            try:
                layer = page.get_textpage()
                text = layer.get_text_bounded().strip()
                layer.close()
                if not text:
                    scanned += 1
                    if scanned > 20:
                        raise ValueError("Divide el PDF en archivos de hasta 20 páginas escaneadas.")
                    scale = min(2.5, 3000 / max(1, *page.get_size()))
                    bitmap = page.render(scale=scale)
                    try:
                        text = image_text(bitmap.to_pil())
                    finally:
                        bitmap.close()
                pages.append(text)
            finally:
                page.close()
    return "\n\n".join(pages).strip()


def process_copy(path, action, target="", replacement=""):
    if action == "replace_text":
        return path.suffix.lower(), replace_office(path, target, replacement)
    if action == "extract_text" and path.suffix.lower() in {
        ".doc", ".xls", ".ppt", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"
    }:
        text = extract_local(path)
        if not text:
            raise ValueError("No se encontró texto legible en el archivo.")
        return ".txt", text.encode("utf-8")
    raise ValueError("Operación no disponible para este formato.")


def replace_office(path: Path, target: str, replacement: str) -> bytes:
    """Replace one unambiguous phrase without re-creating the Office package."""
    if not target or max(len(target), len(replacement)) > 20000 or any(
            ch in target + replacement for ch in "\n\r\t"):
        raise ValueError("Usa un fragmento único de un solo párrafo.")
    word = path.suffix.lower() == ".docx"
    if not word and path.suffix.lower() != ".pptx":
        raise ValueError("La edición con formato admite DOCX y PPTX.")
    parts = (r"word/(?:document|(?:header|footer)\d+)\.xml" if word else r"ppt/slides/slide\d+\.xml")
    ns = ("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}" if word
          else "{http://schemas.openxmlformats.org/drawingml/2006/main}")
    out = io.BytesIO()
    changed = None
    with zipfile.ZipFile(path) as src:
        members = src.infolist()
        if (len(members) > 3000 or len(set(src.namelist())) != len(members)
                or sum(m.file_size for m in members) > 80_000_000
                or any(m.flag_bits & 1 or m.filename.lower().startswith("_xmlsignatures/")
                       or m.filename.lower().endswith("vbaproject.bin") for m in members)):
            raise ValueError("El archivo excede los límites o contiene firmas, cifrado o macros.")
        for member in members:
            if not re.fullmatch(parts, member.filename):
                continue
            parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
            tree = etree.fromstring(src.read(member), parser)
            if tree.getroottree().docinfo.doctype:
                raise ValueError("No se admite una declaración de tipo de documento en Office.")
            for paragraph in tree.iter(ns + "p"):
                # Treat fields, line breaks, drawings and tab stops as text boundaries.
                groups = [[]]
                for node in paragraph.iter():
                    if node.tag == ns + "t" and node.text:
                        groups[-1].append(node)
                    elif node.tag in {ns + tag for tag in ("br", "tab", "fldChar", "cr", "drawing", "fld")}:
                        groups.append([])
                for nodes in groups:
                    text = "".join(n.text for n in nodes)
                    begin = text.find(target)
                    if begin < 0:
                        continue
                    if changed or text.find(target, begin + 1) >= 0:
                        raise ValueError("Hay varias coincidencias. Amplía el fragmento para identificar solo una.")
                    end = begin + len(target)
                    pos = 0
                    for node in nodes:
                        value = node.text
                        stop = pos + len(value)
                        if pos < end and stop > begin:
                            prefix = value[:max(0, begin - pos)]
                            suffix = value[end - pos:]
                            node.text = prefix + (replacement if pos <= begin else "") + suffix
                            if word and node.text != node.text.strip():
                                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        pos = stop
                    changed = member.filename, etree.tostring(tree, encoding="UTF-8", xml_declaration=True)
        if not changed:
            raise ValueError("No se encontró ese fragmento en un párrafo editable.")
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dest:
            for member in members:
                dest.writestr(member.filename, changed[1] if member.filename == changed[0] else src.read(member))
    with zipfile.ZipFile(out) as checked:
        if checked.testzip():
            raise ValueError("Falló la verificación de la copia.")
    return out.getvalue()


def write_verified(target: Path, content: bytes, overwrite: bool = False) -> None:
    """Verify a sibling temporary file before atomically publishing it."""
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".liseth-", delete=False) as out:
        temp = Path(out.name)
    try:
        with temp.open("wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        with temp.open("rb") as check:
            digest = hashlib.sha256()
            for block in iter(lambda: check.read(65536), b""):
                digest.update(block)
        if digest.digest() != hashlib.sha256(content).digest():
            raise OSError("El contenido guardado no superó la verificación.")
        if overwrite:
            os.replace(temp, target)
        elif os.name == "nt":
            temp.rename(target)  # Windows refuses an existing destination atomically.
        else:
            os.link(temp, target)
    finally:
        temp.unlink(missing_ok=True)
