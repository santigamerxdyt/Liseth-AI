"""Read legacy Office text through Windows Search, without launching Office."""
from pathlib import Path
import sys


def read(path):
    import olefile
    import pythoncom
    from win32com.ifilter import ifilter as api

    if path.suffix.lower() not in {".doc", ".ppt", ".xls"} or not olefile.isOleFile(path):
        raise ValueError("Se requiere un documento binario de Office.")
    reader = api.LoadIFilter(str(path))
    reader.Init(api.IFILTER_INIT_APPLY_INDEX_ATTRIBUTES | api.IFILTER_INIT_CANON_PARAGRAPHS)
    parts = []
    length = 0
    while True:
        try:
            chunk = reader.GetChunk()
        except pythoncom.com_error as exc:
            if exc.hresult == api.FILTER_E_END_OF_CHUNKS:
                break
            raise
        if chunk[2] != api.CHUNK_TEXT:
            continue
        while True:
            try:
                text = reader.GetText()
            except pythoncom.com_error as exc:
                if exc.hresult in (api.FILTER_E_NO_MORE_TEXT, api.FILTER_E_NO_TEXT):
                    break
                raise
            if not text:
                break
            length += len(text)
            if length > 2_000_000:
                raise ValueError("Documento demasiado extenso.")
            parts.append(text)
    return "\n".join(parts).strip()


if __name__ == "__main__":
    sys.stdout.buffer.write(read(Path(sys.argv[1])).encode("utf-8"))
