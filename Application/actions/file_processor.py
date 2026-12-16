"""Work with a file the user dropped on AURON: read it, explain it, convert it.

Each kind of file has a small handler with its own actions. The AI work
(summaries, image descriptions, transcripts) goes to Gemini, which reads
PDFs, images, audio and video directly, so no PDF or media library is
required. Text-only jobs fall back to AURON's other AI providers when Gemini
is busy. Spreadsheets are read with the standard ``csv`` module and
``openpyxl``; media editing uses ffmpeg when it is installed.

Results go next to the original file as ``<name>_<what>.<ext>``; the
original is never changed.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

_INLINE_LIMIT = 19 * 1024 * 1024     # Gemini's limit for files sent inside a request
_TEXT_LIMIT = 40_000                 # characters of a document given to the AI
_PREVIEW = 500                       # characters shown before "full result saved"

KINDS = {
    "image": {"jpg", "jpeg", "png", "gif", "webp", "bmp", "tiff", "heic"},
    "pdf": {"pdf"},
    "word": {"docx"},
    "text": {"txt", "md", "rst", "log", "rtf"},
    "table": {"csv", "tsv", "xlsx", "xlsm"},
    "json": {"json", "xml", "yaml", "yml", "toml"},
    "code": {"py", "js", "ts", "jsx", "tsx", "html", "css", "java", "c", "h", "cpp", "cs", "go",
             "rs", "rb", "php", "swift", "kt", "sh", "ps1", "bat", "lua", "sql", "r"},
    "audio": {"mp3", "wav", "ogg", "m4a", "aac", "flac", "wma", "opus"},
    "video": {"mp4", "mov", "mkv", "avi", "webm", "wmv", "m4v", "3gp"},
    "archive": {"zip", "tar", "gz", "tgz", "bz2", "xz"},
    "slides": {"pptx"},
}

MIME = {
    "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "webp": "image/webp", "gif": "image/gif", "heic": "image/heic", "bmp": "image/bmp",
    "mp3": "audio/mp3", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4", "aac": "audio/aac",
    "flac": "audio/flac", "opus": "audio/ogg", "mp4": "video/mp4", "mov": "video/quicktime",
    "webm": "video/webm", "mkv": "video/x-matroska", "avi": "video/x-msvideo", "m4v": "video/mp4",
}


class ProcessError(Exception):
    pass


def kind_of(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    return next((k for k, exts in KINDS.items() if ext in exts), "other")


def _size(path: Path) -> str:
    n = float(path.stat().st_size)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _out(src: Path, label: str, ext: str | None = None) -> Path:
    """A new file beside the original that doesn't overwrite anything."""
    ext = ext if ext is not None else src.suffix
    candidate = src.with_name(f"{src.stem}_{label}{ext}")
    n = 2
    while candidate.exists():
        candidate = src.with_name(f"{src.stem}_{label}_{n}{ext}")
        n += 1
    return candidate


def _deliver(src: Path, label: str, text: str, save: bool = True) -> str:
    """Return short results as they are; save long ones and show the start."""
    text = text.strip()
    if not save or len(text) <= _PREVIEW * 2:
        return text
    out = _out(src, label, ".txt")
    out.write_text(text, encoding="utf-8")
    return f"{text[:_PREVIEW].rstrip()}...\n\nThe full result is saved as {out.name}."


# ── AI ───────────────────────────────────────────────────────────────────────

def ask(prompt: str, attachment: Path | None = None) -> str:
    """Ask Gemini, optionally about a file. Text-only questions fall back to
    AURON's provider chain when no Gemini key works."""
    from actions.web_search import gemini_key_list

    failure: Exception | None = None
    keys = gemini_key_list()
    if keys:
        from google import genai
        from google.genai import types

        contents: list = [prompt]
        if attachment is not None:
            mime = MIME.get(attachment.suffix.lower().lstrip("."))
            if not mime:
                raise ProcessError(f"I can't send {attachment.suffix} files to the AI.")
            if attachment.stat().st_size > _INLINE_LIMIT:
                raise ProcessError(f"{attachment.name} is {_size(attachment)}; the AI takes files up to 19 MB.")
            contents.append(types.Part.from_bytes(data=attachment.read_bytes(), mime_type=mime))
        for key in keys:
            client = genai.Client(api_key=key)
            try:
                reply = client.models.generate_content(model="gemini-flash-latest", contents=contents)
                if reply.text and reply.text.strip():
                    return reply.text.strip()
            except Exception as e:
                failure = e
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    continue
                break
    if attachment is None:
        from core.providers import AI
        text = AI.generate(prompt, max_tokens=2500)
        if text and not text.startswith("[AI error"):
            return text.strip()
    reason = "every Gemini key is out of quota" if failure and "429" in str(failure) else (failure or "no Gemini key is set")
    raise ProcessError(f"The AI couldn't read this file right now ({reason}).")


def _instruction(args: dict, default: str) -> str:
    extra = str(args.get("instruction") or "").strip()
    return extra or default


# ── Text extraction ──────────────────────────────────────────────────────────

def pdf_text(path: Path) -> str:
    """Text layer of a PDF, if a PDF library is installed ('' otherwise)."""
    for module in ("pypdf", "PyPDF2"):
        try:
            lib = __import__(module)
            return "\n".join((page.extract_text() or "") for page in lib.PdfReader(str(path)).pages)
        except ImportError:
            continue
        except Exception:
            return ""
    return ""


def document_text(path: Path) -> str:
    kind = kind_of(path)
    if kind == "word":
        from docx import Document
        doc = Document(str(path))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            parts += [" | ".join(c.text for c in row.cells) for row in table.rows]
        return "\n".join(parts)
    if kind == "slides":
        from pptx import Presentation
        slides = []
        for i, slide in enumerate(Presentation(str(path)).slides, 1):
            lines = [s.text_frame.text for s in slide.shapes if s.has_text_frame and s.text_frame.text.strip()]
            slides.append(f"Slide {i}:\n" + "\n".join(lines))
        return "\n\n".join(slides)
    if kind == "pdf":
        return pdf_text(path)
    return path.read_text(encoding="utf-8", errors="replace")


# ── Handlers ─────────────────────────────────────────────────────────────────

_DOC_PROMPTS = {
    "summarize": "Summarise this document clearly: the main points first, then key details.",
    "analyze": "Analyse this document: purpose, main arguments or facts, and anything notable.",
    "fix": "Correct the grammar, spelling and wording of this text. Return only the corrected text.",
    "reformat": "Rewrite this text with clear headings, paragraphs and lists. Keep all the content.",
    "to_bullet": "Turn this text into a concise bullet-point summary.",
    "translate_hint": "Say what language this is in and summarise what it says in English.",
}


def handle_document(path: Path, action: str, args: dict) -> str:
    action = action or "summarize"
    kind = kind_of(path)
    if action == "info" and kind == "pdf":
        text = pdf_text(path)
        return f"{path.name}: PDF, {_size(path)}" + (f", about {len(text.split())} words." if text else ".")
    text = "" if kind == "pdf" and action != "extract_text" else document_text(path)
    if action in ("extract_text", "read"):
        text = text or (ask("Return all the text in this document, keeping its structure.", path)
                        if kind == "pdf" else "")
        if not text.strip():
            raise ProcessError(f"{path.name} has no text in it.")
        if kind == "text":
            return _deliver(path, "text", text, save=False)[:4000]
        out = _out(path, "text", ".txt")
        out.write_text(text, encoding="utf-8")
        return f"Saved the text ({len(text.split())} words) as {out.name}."
    if action == "word_count":
        text = text or pdf_text(path)
        if not text:
            raise ProcessError("I can't count words in this PDF without a PDF reader installed.")
        return f"{len(text.split())} words, {len(text)} characters, {text.count(chr(10)) + 1} lines."
    if action == "to_word":
        text = text or pdf_text(path) or ask("Return all the text in this document, keeping paragraphs.", path)
        from docx import Document
        doc = Document()
        doc.add_heading(path.stem, level=1)
        for para in re.split(r"\n\s*\n", text):
            if para.strip():
                doc.add_paragraph(para.strip())
        out = _out(path, "converted", ".docx")
        doc.save(str(out))
        return f"Saved a Word version as {out.name}."

    prompt = _instruction(args, _DOC_PROMPTS.get(action, f"{action} this document."))
    if kind == "pdf":
        result = ask(prompt, path)                       # Gemini reads the PDF itself, scans included
    else:
        if not text.strip():
            raise ProcessError(f"{path.name} is empty.")
        result = ask(f"{prompt}\n\n---\n{text[:_TEXT_LIMIT]}")
    return _deliver(path, action, result, args.get("save", True))


def handle_image(path: Path, action: str, args: dict) -> str:
    from PIL import Image

    action = action or "describe"
    prompts = {
        "describe": "Describe this image in detail.",
        "analyze": "Analyse this image: what it shows, any text, and anything notable.",
        "ocr": "Write out all the text in this image, keeping its layout. Return only the text.",
        "read": "Write out all the text in this image, keeping its layout. Return only the text.",
        "extract_text": "Write out all the text in this image, keeping its layout. Return only the text.",
    }
    if action in prompts or args.get("instruction"):
        return _deliver(path, "text" if action in ("ocr", "read", "extract_text") else "description",
                        ask(_instruction(args, prompts.get(action, "Describe this image.")), path),
                        args.get("save", True))
    with Image.open(path) as img:
        w, h = img.size
        if action == "info":
            return f"{path.name}: {img.format}, {w}x{h} pixels, {img.mode}, {_size(path)}."
        if action == "resize":
            scale = float(args.get("scale") or 0)
            tw, th = int(args.get("width") or 0), int(args.get("height") or 0)
            if scale:
                tw, th = int(w * scale), int(h * scale)
            elif tw and not th:
                th = round(h * tw / w)
            elif th and not tw:
                tw = round(w * th / h)
            if not (tw and th):
                raise ProcessError("Give a width, a height or a scale such as 0.5.")
            out = _out(path, f"{tw}x{th}")
            img.resize((tw, th), Image.LANCZOS).save(out)
            return f"Resized from {w}x{h} to {tw}x{th}: {out.name}."
        if action == "convert":
            fmt = str(args.get("format") or "png").lower().lstrip(".")
            fmt = "jpeg" if fmt == "jpg" else fmt
            out = _out(path, "converted", "." + ("jpg" if fmt == "jpeg" else fmt))
            (img.convert("RGB") if fmt in ("jpeg", "bmp") else img).save(out, fmt.upper())
            return f"Saved as {out.name}."
        if action == "compress":
            quality = max(10, min(int(args.get("quality") or 70), 95))
            out = _out(path, "compressed", ".jpg")
            img.convert("RGB").save(out, "JPEG", quality=quality, optimize=True)
            return f"Compressed {_size(path)} to {_size(out)}: {out.name}."
    raise ProcessError("For images I can describe, read text (ocr), resize, convert, compress or give info.")


def _read_table(path: Path) -> list[list[str]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(str(path), read_only=True, data_only=True)
        rows = [["" if v is None else str(v) for v in row] for row in wb.active.iter_rows(values_only=True)]
        wb.close()
    else:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        dialect = csv.excel_tab if path.suffix.lower() == ".tsv" else csv.Sniffer().sniff(raw[:4096], ",;\t|")
        rows = list(csv.reader(raw.splitlines(), dialect))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise ProcessError(f"{path.name} has no rows.")
    return rows


def _number(value: str) -> float | None:
    try:
        return float(value.replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def _write_rows(path: Path, rows: list[list[str]]) -> None:
    if path.suffix == ".xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        for r in rows:
            wb.active.append(r)
        wb.save(str(path))
    else:
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            csv.writer(fh).writerows(rows)


def handle_table(path: Path, action: str, args: dict) -> str:
    action = action or "analyze"
    rows = _read_table(path)
    header, body = rows[0], rows[1:]
    if action == "info":
        return f"{path.name}: {len(body)} rows, {len(header)} columns ({', '.join(header)})."
    if action == "stats":
        lines = [f"{len(body)} rows."]
        for i, name in enumerate(header):
            nums = [n for n in (_number(r[i]) for r in body if i < len(r)) if n is not None]
            if len(nums) >= max(1, len(body) // 2):
                lines.append(f"{name}: min {min(nums):g}, max {max(nums):g}, "
                             f"average {statistics.fmean(nums):.4g}, total {sum(nums):g}")
            else:
                values = [r[i] for r in body if i < len(r) and r[i].strip()]
                distinct = set(values)
                if len(distinct) == len(values):
                    lines.append(f"{name}: every value is different")
                else:
                    common = max(distinct, key=values.count)
                    lines.append(f"{name}: {len(distinct)} different values, most common '{common}'")
        return "\n".join(lines)
    if action in ("filter", "sort"):
        column = str(args.get("column") or "")
        match = [h for h in header if h.strip().lower() == column.strip().lower()]
        if not match:
            raise ProcessError(f"There's no column called '{column}'. Columns: {', '.join(header)}.")
        i = header.index(match[0])
        cell = lambda r: r[i] if i < len(r) else ""
        if action == "sort":
            numeric = all(_number(cell(r)) is not None for r in body if cell(r).strip())
            body = sorted(body, key=lambda r: (_number(cell(r)) or 0) if numeric else cell(r).lower(),
                          reverse=args.get("ascending") is False)
            label = "sorted"
        else:
            value, cond = str(args.get("value") or ""), str(args.get("condition") or "equals").lower()
            tests = {
                "equals": lambda c: c.strip().lower() == value.strip().lower(),
                "contains": lambda c: value.lower() in c.lower(),
                "gt": lambda c: (_number(c) is not None and _number(value) is not None and _number(c) > _number(value)),
                "lt": lambda c: (_number(c) is not None and _number(value) is not None and _number(c) < _number(value)),
            }
            body = [r for r in body if tests.get(cond, tests["equals"])(cell(r))]
            label = "filtered"
        out = _out(path, label, ".xlsx" if path.suffix.lower() in (".xlsx", ".xlsm") else ".csv")
        _write_rows(out, [header] + body)
        return f"{len(body)} rows, saved as {out.name}."
    if action in ("convert", "to_csv", "to_excel", "to_json"):
        fmt = {"to_csv": "csv", "to_excel": "xlsx", "to_json": "json"}.get(
            action, str(args.get("format") or "csv").lower().lstrip("."))
        out = _out(path, "converted", "." + ("xlsx" if fmt in ("excel", "xlsx") else fmt))
        if out.suffix == ".json":
            out.write_text(json.dumps([dict(zip(header, r)) for r in body], indent=2, ensure_ascii=False),
                           encoding="utf-8")
        elif out.suffix in (".csv", ".xlsx"):
            _write_rows(out, rows)
        else:
            raise ProcessError("I can convert tables to CSV, Excel or JSON.")
        return f"Saved as {out.name}."
    sample = "\n".join(", ".join(r) for r in rows[:60])
    prompt = _instruction(args, "Analyse this table: what it contains, trends, outliers and the key takeaways.")
    return _deliver(path, "analysis",
                    ask(f"{prompt}\n\nTable ({len(body)} rows; first 60 shown):\n{sample}"),
                    args.get("save", True))


def handle_json(path: Path, action: str, args: dict) -> str:
    action = action or "analyze"
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            return f"{path.name} isn't valid JSON: {e.msg} at line {e.lineno}, column {e.colno}."
        if action == "validate":
            return f"{path.name} is valid JSON ({type(data).__name__}, {_size(path)})."
        if action == "format":
            out = _out(path, "formatted", ".json")
            out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            return f"Saved a formatted copy as {out.name}."
        if action == "to_csv":
            if not (isinstance(data, list) and data and all(isinstance(x, dict) for x in data)):
                raise ProcessError("Only a list of objects can become a CSV.")
            cols = list(dict.fromkeys(k for item in data for k in item))
            out = _out(path, "converted", ".csv")
            _write_rows(out, [cols] + [[json.dumps(x.get(c)) if isinstance(x.get(c), (dict, list))
                                        else ("" if x.get(c) is None else str(x.get(c))) for c in cols]
                                       for x in data])
            return f"Saved {len(data)} rows as {out.name}."
    elif action == "validate":
        if path.suffix.lower() == ".xml":
            import xml.etree.ElementTree as ET
            try:
                ET.fromstring(raw)
                return f"{path.name} is well-formed XML."
            except ET.ParseError as e:
                return f"{path.name} isn't well-formed XML: {e}."
    prompt = _instruction(args, f"Explain what this {path.suffix.lstrip('.').upper()} data contains and its structure.")
    return _deliver(path, "analysis", ask(f"{prompt}\n\n{raw[:_TEXT_LIMIT]}"), args.get("save", True))


_CODE_PROMPTS = {
    "explain": "Explain what this code does, section by section, in plain language.",
    "summarize": "Summarise what this code does in a few sentences.",
    "review": "Review this code: bugs, risky spots and concrete improvements, most important first.",
    "fix": "Fix the bugs in this code. Return the complete corrected file in one code block, then a short list of changes.",
    "optimize": "Make this code faster and clearer without changing behaviour. Return the complete file in one code block, then a short list of changes.",
    "document": "Add docstrings and helpful comments to this code. Return the complete file in one code block.",
    "test": "Write unit tests for this code in one code block.",
}


def handle_code(path: Path, action: str, args: dict) -> str:
    action = action or "explain"
    source = path.read_text(encoding="utf-8", errors="replace")
    lang = path.suffix.lstrip(".")
    if action == "info":
        return f"{path.name}: {source.count(chr(10)) + 1} lines, {_size(path)}."
    if action == "run":
        if lang != "py":
            raise ProcessError("I can only run Python files.")
        done = subprocess.run([sys.executable, str(path)], capture_output=True, text=True,
                              timeout=60, cwd=str(path.parent))
        output = (done.stdout + done.stderr).strip()
        return f"Exit code {done.returncode}.\n{output[-3000:]}" if output else f"Finished with exit code {done.returncode} and no output."
    prompt = _instruction(args, _CODE_PROMPTS.get(action, f"{action}."))
    result = ask(f"{prompt}\n\n```{lang}\n{source[:_TEXT_LIMIT]}\n```")
    if action in ("fix", "optimize", "document", "test") and args.get("save", True):
        block = re.search(r"```[\w+-]*\n(.*?)```", result, re.DOTALL)
        if block:
            out = _out(path, "tests" if action == "test" else action)
            out.write_text(block.group(1), encoding="utf-8")
            notes = result[block.end():].strip()
            return f"Saved as {out.name}." + (f"\n{notes[:1500]}" if notes else "")
    return _deliver(path, action, result, args.get("save", True))


def _ffmpeg(*cmd: str, timeout: int = 1800) -> None:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ProcessError("This needs ffmpeg, which isn't installed. Install it with: winget install ffmpeg")
    done = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", *cmd],
                          capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise ProcessError(f"ffmpeg failed: {done.stderr.strip()[-300:]}")


def _media_info(path: Path) -> str:
    probe = shutil.which("ffprobe")
    if not probe:
        return f"{path.name}: {_size(path)}."
    done = subprocess.run([probe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams",
                           str(path)], capture_output=True, text=True, timeout=20)
    data = json.loads(done.stdout or "{}")
    secs = int(float(data.get("format", {}).get("duration", 0)))
    parts = [f"{secs // 60}m {secs % 60}s", _size(path)]
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if video:
        parts.insert(1, f"{video.get('width')}x{video.get('height')}")
    return f"{path.name}: " + ", ".join(parts) + "."


def handle_media(path: Path, action: str, args: dict) -> str:
    is_video = kind_of(path) == "video"
    action = action or ("info" if is_video else "transcribe")
    if action == "info":
        return _media_info(path)
    if action == "transcribe":
        text = ask("Transcribe all the speech in this recording. Mark a change of speaker with a new line.", path)
        out = _out(path, "transcript", ".txt")
        out.write_text(text, encoding="utf-8")
        return f"Saved the transcript as {out.name}.\n\n{text[:_PREVIEW]}"
    if action in ("describe", "summarize", "analyze"):
        return ask(_instruction(args, "Summarise what happens in this recording."), path)
    if action == "trim":
        out = _out(path, "trimmed")
        extra = ["-to", str(args["end"])] if args.get("end") else []
        _ffmpeg("-ss", str(args.get("start") or 0), *extra, "-i", str(path), "-c", "copy", str(out))
        return f"Saved the trimmed part as {out.name}."
    if action == "convert":
        fmt = str(args.get("format") or ("mp4" if is_video else "mp3")).lower().lstrip(".")
        out = _out(path, "converted", "." + fmt)
        _ffmpeg("-i", str(path), str(out))
        return f"Saved as {out.name}."
    if action == "extract_audio":
        out = _out(path, "audio", ".mp3")
        _ffmpeg("-i", str(path), "-vn", "-q:a", "2", str(out))
        return f"Saved the sound as {out.name}."
    if action == "extract_frame":
        at = str(args.get("timestamp") or "00:00:01")
        out = _out(path, "frame", ".jpg")
        _ffmpeg("-ss", at, "-i", str(path), "-frames:v", "1", str(out), timeout=60)
        return f"Saved the frame at {at} as {out.name}."
    if action == "compress":
        crf = str(max(18, min(int(args.get("quality") or 28), 40)))
        out = _out(path, "compressed", ".mp4")
        _ffmpeg("-i", str(path), "-c:v", "libx264", "-crf", crf, "-preset", "medium", "-c:a", "aac", str(out))
        return f"Compressed {_size(path)} to {_size(out)}: {out.name}."
    raise ProcessError("For audio and video I can transcribe, summarise, trim, convert, "
                       "extract audio or a frame, compress or give info.")


def handle_archive(path: Path, action: str, args: dict) -> str:
    action = action or "list"
    is_zip = zipfile.is_zipfile(path)
    if action == "list":
        if is_zip:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
        else:
            with tarfile.open(path) as t:
                names = t.getnames()
        shown = "\n".join(f"  {n}" for n in names[:40])
        more = f"\n  ...and {len(names) - 40} more" if len(names) > 40 else ""
        return f"{path.name} holds {len(names)} items:\n{shown}{more}"
    if action == "extract":
        dest = Path(args["destination"]) if args.get("destination") else _out(path, "files", "")
        dest.mkdir(parents=True, exist_ok=True)
        if is_zip:
            with zipfile.ZipFile(path) as z:      # zipfile drops ../ and absolute paths
                z.extractall(dest)
        else:
            with tarfile.open(path) as t:
                t.extractall(dest, filter="data")  # refuses paths that escape dest
        return f"Extracted into {dest}."
    raise ProcessError("For archives I can list or extract.")


def handle_other(path: Path, action: str, args: dict) -> str:
    sample = path.read_bytes()[:20_000]
    if b"\x00" in sample[:2000]:
        raise ProcessError(f"{path.name} is a binary {path.suffix or 'file'} I can't read.")
    prompt = _instruction(args, action or "Describe what this file contains and what it could be used for.")
    return ask(f"File {path.name}:\n{sample.decode('utf-8', 'replace')}\n\n{prompt}")


HANDLERS = {
    "image": handle_image, "pdf": handle_document, "word": handle_document, "text": handle_document,
    "slides": handle_document, "table": handle_table, "json": handle_json, "code": handle_code,
    "audio": handle_media, "video": handle_media, "archive": handle_archive, "other": handle_other,
}


def file_processor(parameters: dict | None = None, player=None, speak=None, **_) -> str:
    args = dict(parameters or {})
    raw = str(args.get("file_path") or "").strip().strip('"')
    if not raw:
        return "Which file? Drop it on AURON or give me its path."
    path = Path(raw).expanduser()
    if not path.is_file():
        return f"I can't find the file {raw}."
    kind = kind_of(path)
    action = str(args.get("action") or "").strip().lower()
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[file] {kind} {path.name} {action or 'auto'}")
        except Exception:
            pass
    try:
        return HANDLERS[kind](path, action, args) or "Done."
    except ProcessError as e:
        return str(e)
    except subprocess.TimeoutExpired:
        return "That took too long, so I stopped it."
    except ImportError as e:
        return f"A library this needs isn't installed ({e.name})."
    except Exception as e:
        return f"I couldn't process {path.name}: {e}"


TOOL = {
    "name": "file_processor",
    "description": "Processes any file that the user has uploaded or dropped onto the interface. Use this when the user refers to an uploaded file and wants an action on it. Supports: images (describe/ocr/resize/compress/convert), PDFs (summarize/extract_text/to_word), Word docs & text files (summarize/fix/reformat/translate), CSV/Excel (analyze/stats/filter/sort/convert), JSON/XML (validate/format/analyze), code files (explain/review/fix/optimize/run/document/test), audio (transcribe/trim/convert/info), video (trim/extract_audio/extract_frame/compress/transcribe/info), archives (list/extract), presentations (summarize/extract_text). ALWAYS call this tool when a file has been uploaded and the user gives a command about it. If the user's command is ambiguous, pick the most logical action for that file type.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {"type": "STRING", "description": "Full path to the uploaded file. Leave empty to use the currently uploaded file."},
            "action": {"type": "STRING", "description": "What to do with the file. Examples by type:\nimage: describe | ocr | resize | compress | convert | info\npdf: summarize | extract_text | to_word | info\ndocx/txt: summarize | fix | reformat | translate_hint | word_count | to_bullet\ncsv/excel: analyze | stats | filter | sort | convert | info\njson: validate | format | analyze | to_csv\ncode: explain | review | fix | optimize | run | document | test\naudio: transcribe | trim | convert | info\nvideo: trim | extract_audio | extract_frame | compress | transcribe | info | convert\narchive: list | extract\npptx: summarize | extract_text | analyze"},
            "instruction": {"type": "STRING", "description": "Free-form instruction if action doesn't cover it. E.g. 'translate this to Telugu', 'find all email addresses'"},
            "format": {"type": "STRING", "description": "Target format for conversion. E.g. 'mp3', 'pdf', 'csv', 'png'"},
            "width": {"type": "INTEGER", "description": "Target width for image resize"},
            "height": {"type": "INTEGER", "description": "Target height for image resize"},
            "scale": {"type": "NUMBER", "description": "Scale factor for image resize (e.g. 0.5)"},
            "quality": {"type": "INTEGER", "description": "Quality 1-100 for image/video compress"},
            "start": {"type": "STRING", "description": "Start time for trim: seconds or HH:MM:SS"},
            "end": {"type": "STRING", "description": "End time for trim: seconds or HH:MM:SS"},
            "timestamp": {"type": "STRING", "description": "Timestamp for video frame extraction HH:MM:SS"},
            "column": {"type": "STRING", "description": "Column name for CSV filter/sort"},
            "value": {"type": "STRING", "description": "Filter value for CSV filter"},
            "condition": {"type": "STRING", "description": "Filter condition: equals|contains|gt|lt"},
            "ascending": {"type": "BOOLEAN", "description": "Sort order for CSV sort (default: true)"},
            "save": {"type": "BOOLEAN", "description": "Save result to file (default: true)"},
            "destination": {"type": "STRING", "description": "Output folder for archive extract"},
        },
        "required": [],
    },
    "handler": file_processor,
}
