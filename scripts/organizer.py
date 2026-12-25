"""Private document organizer: read titles, propose names and folders, move only after approval.

Everything runs on this computer. Nothing is sent to Claude or anywhere else.
Flow: scan() builds a plan (changes nothing)  ->  you review it  ->  apply_plan() moves the files you approved
      ->  undo_last() puts the last run back.
"""
import csv
import functools
import heapq
import json
import multiprocessing
import os
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(__file__))
from common import DATA, IMG, ROOT, VID, WORK, load, save

PLAN = os.path.join(DATA, "org_plan.json")
RUNS = os.path.join(WORK, "organizer_runs")
RULES = os.path.join(ROOT, "organizer_rules.json")

READABLE = {".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv"}
LEGACY = {".doc", ".ppt", ".xls", ".rtf", ".odt", ".odp", ".ods"}   # can't be read here: sorted by file name only
SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin", "system volume information",
             "recovery", "msocache", "perflogs", "node_modules", ".git", ".venv", "venv", "__pycache__", "site-packages", "_review",
             "windowsapps", "onedrivetemp", "cache", "caches", "temp", "tmp"}
SYSTEM_DIRS = {"windows", "program files", "program files (x86)", "programdata", "system32"}
SKIP_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}
# a folder holding any of these is an app or a code project: moving files out of it could break it, so the whole folder is skipped
APP_EXT = {".dll", ".pyd", ".sys", ".jar", ".so", ".dylib", ".msi"}
PROJECT_FILES = {"package.json", "pyproject.toml", "requirements.txt", "setup.py", "manage.py", "pom.xml", "build.gradle", "cargo.toml",
                 "go.mod", "cmakelists.txt", "pyvenv.cfg", "composer.json", "gemfile"}
PROJECT_EXT = {".sln", ".csproj", ".xcodeproj", ".uproject"}
CLOUD_ATTRS = 0x400000 | 0x40000 | 0x1000     # Windows: recall on data access / on open / offline = OneDrive "online-only" file
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
MAX_PATH = 240
TEXT_LIMIT = 6000
# source code and web/project files: left exactly where they are (moving them breaks projects and makes a mess)
CODE_EXT = {".py", ".pyc", ".pyw", ".ipynb", ".js", ".mjs", ".jsx", ".ts", ".tsx", ".html", ".htm", ".css", ".scss", ".json", ".xml", ".yml", ".yaml",
            ".toml", ".ini", ".cfg", ".java", ".class", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".php", ".rb", ".swift", ".kt", ".sql",
            ".sh", ".bat", ".cmd", ".ps1", ".vue", ".map", ".lock", ".log", ".env", ".gitignore", ".vcxproj", ".gradle", ".jar"}
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst"}
INSTALLER_EXT = {".exe", ".msi", ".msix", ".appx", ".apk", ".xapk", ".dmg", ".pkg", ".iso", ".deb", ".rpm", ".bat", ".cmd"}
DEFAULTS = {"min_kb": 30, "photos": True, "videos": True}
CAMERA_NAME = re.compile(r"^(img|dsc|dscn|pxl|mvimg|p\d{7}|image)[-_ ]?\d|-wa\d+", re.I)


class Cancelled(Exception):
    pass


class Control:
    """Pause / resume / stop for a running job."""
    def __init__(self):
        self._run = threading.Event()
        self._run.set()
        self.stop = False

    def reset(self):
        self.stop = False
        self._run.set()

    def pause(self, on=True):
        self._run.clear() if on else self._run.set()

    @property
    def paused(self):
        return not self._run.is_set()

    def halt(self):
        self.stop = True
        self._run.set()

    def check(self):
        while not self._run.wait(0.2):
            pass
        if self.stop:
            raise Cancelled()


COLLEGE = {"Assignment": "Assignments", "Notes": "Notes", "Exam": "Exams", "Practical": "Practicals", "Syllabus": "Syllabus"}
OTHER_FOLDER = {"Certificate": "Certificates", "Finance": "Finance", "Resume": "Resume", "Personal": "Personal"}

# (type, [(regex, weight)], filename regex)
TYPE_RULES = [
    ("Certificate", [(r"this is to certify", 5), (r"certificate no", 4), (r"certificate of (completion|achievement|participation|appreciation|excellence)", 4),
                     (r"\bcertificate\b", 2), (r"has successfully (completed|cleared|passed)", 3), (r"awarded to", 2)], r"certificate|\bcert\b"),
    ("Assignment", [(r"assignment\s*(no|number|#)", 5), (r"\bassignment\b", 2), (r"date of submission", 3), (r"maximum marks", 1)], r"assign"),
    ("Exam", [(r"question paper", 5), (r"\b(end|mid|in)[\s\-]*sem(ester)?\b", 3), (r"all questions are compulsory|attempt any", 2),
              (r"\bexam(ination)?\b", 2)], r"\bqp\b|question|paper|exam"),
    ("Practical", [(r"practical\s*(no|number)", 5), (r"lab manual", 4), (r"\bexperiment\s*(no|number)", 4), (r"\baim\s*:", 2)], r"practical|\blab\b"),
    ("Syllabus", [(r"\bsyllabus\b", 4), (r"course (outcomes|objectives)", 2), (r"\bcredits?\b", 1)], r"syllabus"),
    ("Notes", [(r"\bunit[\s\-–:]*\d+", 3), (r"\bunit[\s\-–]*(i{1,3}|iv|v)\b", 3), (r"\bchapter\s*\d+", 2), (r"\bmodule\s*\d+", 2),
               (r"\blecture\b", 2), (r"\bnotes\b", 3)], r"unit|notes|chapter|lecture|module"),
    ("Finance", [(r"\binvoice\b", 4), (r"\breceipt\b", 3), (r"bank statement|account statement", 4), (r"\bgst(in)?\b", 3),
                 (r"amount (due|paid)", 3), (r"\btax\b", 2)], r"invoice|receipt|\bbill\b|statement"),
    ("Resume", [(r"curriculum vitae|\bresume\b", 5), (r"\bobjective\b", 1), (r"\bskills\b", 1), (r"\beducation\b", 1)], r"resume|\bcv\b"),
    ("Personal", [(r"aadhaar|aadhar|passport|pan card|permanent account number|driving licen[sc]e|voter id", 5)], r"aadhaar|aadhar|passport|licen[sc]e"),
]
ISSUERS = {"coursera": "Coursera", "udemy": "Udemy", "nptel": "NPTEL", "swayam": "SWAYAM", "edx": "edX", "hackerrank": "HackerRank",
           "infosys": "Infosys", "nasscom": "NASSCOM", "cisco": "Cisco", "oracle": "Oracle", "ibm": "IBM", "linkedin": "LinkedIn",
           "amazon web services": "AWS", "microsoft": "Microsoft", "google": "Google"}


# ---------- names ----------
def sanitize(name, limit=120):
    """Make text safe as a Windows/Mac/Linux file or folder name."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    if name.lower() in RESERVED:
        name += "_"
    return name[:limit].rstrip(" .") or "Untitled"


def tidy_stem(stem):
    s = re.sub(r"[_]+", " ", stem)
    s = re.sub(r"\s*-\s*", " - ", s)
    return re.sub(r"\s+", " ", s).strip()


def good_title(t):
    t = (t or "").strip()
    if len(t) < 4 or re.match(r"(?i)^(microsoft|untitled|document\d*|slide|powerpoint|presentation\d*|new )", t):
        return ""
    if re.search(r"(?i)\.(docx?|pptx?|pdf|xlsx?)$", t):
        return ""
    return t


def first_line_title(text):
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip(" -–•|")
        letters = sum(c.isalpha() for c in line)
        if 6 <= len(line) <= 90 and letters >= 0.6 * len(line) and not re.match(r"(?i)^(page|slide|\d)", line):
            return line
    return ""


# ---------- reading files ----------
def tesseract_ready():
    try:
        import pytesseract
    except ImportError:
        return False
    cmd = shutil.which("tesseract")
    if not cmd:
        for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if os.path.exists(p):
                cmd = p
    if not cmd:
        return False
    pytesseract.pytesseract.tesseract_cmd = cmd
    return True


def ocr_image(img):
    import pytesseract
    from PIL import Image
    img = img.convert("L")
    if img.width < 1600:    # small screenshots read much better when enlarged
        img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    return pytesseract.image_to_string(img)


def read_pdf(path, ocr):
    import fitz
    doc = fitz.open(path)
    if doc.needs_pass:
        return {"title": "", "text": "", "note": "password protected"}
    title = good_title((doc.metadata or {}).get("title"))
    text = ""
    for i in range(min(len(doc), 6)):
        text += doc[i].get_text() + "\n"
        if len(text) > TEXT_LIMIT:
            break
    note = ""
    if len(text.strip()) < 40:
        if ocr:
            from PIL import Image
            import io
            for i in range(min(len(doc), 2)):
                png = doc[i].get_pixmap(dpi=150).tobytes("png")
                text += ocr_image(Image.open(io.BytesIO(png))) + "\n"
            note = "scanned PDF read with OCR"
        else:
            note = "scanned PDF, OCR not installed"
    doc.close()
    return {"title": title, "text": text[:TEXT_LIMIT], "note": note}


def read_docx(path):
    from docx import Document
    d = Document(path)
    parts = [p.text for p in d.paragraphs if p.text.strip()][:120]
    for t in d.tables[:3]:
        for row in t.rows[:10]:
            parts.append(" ".join(c.text for c in row.cells))
    return {"title": good_title(d.core_properties.title), "text": "\n".join(parts)[:TEXT_LIMIT], "note": ""}


def read_pptx(path):
    from pptx import Presentation
    p = Presentation(path)
    parts, title = [], ""
    for n, s in enumerate(p.slides):
        if n >= 40:
            break
        for sh in s.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                parts.append(sh.text_frame.text)
        if n == 0 and s.shapes.title is not None and s.shapes.title.has_text_frame:
            title = good_title(s.shapes.title.text_frame.text)
    return {"title": title or good_title(p.core_properties.title), "text": "\n".join(parts)[:TEXT_LIMIT], "note": ""}


def read_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    parts = list(wb.sheetnames)
    for ws in wb.worksheets[:2]:
        for row in ws.iter_rows(min_row=1, max_row=30, values_only=True):
            parts.append(" ".join(str(c) for c in row if c is not None))
    wb.close()
    return {"title": "", "text": "\n".join(parts)[:TEXT_LIMIT], "note": ""}


def exif_date(exif):
    """Date a photo was taken (EXIF), as a timestamp, or None."""
    try:
        raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        return time.mktime(time.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S")) if raw else None
    except Exception:
        return None


def read_image(path, ocr):
    from PIL import Image
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except ImportError:
        pass
    base = os.path.basename(path)
    im = Image.open(path)
    exif = im.getexif()
    date = exif_date(exif)
    if exif.get(271) or CAMERA_NAME.search(base):        # camera make in EXIF, or a camera/WhatsApp file name: a photo
        return {"title": "", "text": "", "note": "photo", "media": "photo", "camera": True, "date": date}
    if im.width < 300 or im.height < 200:
        return {"title": "", "text": "", "note": "small image", "media": "tiny"}
    if not ocr:
        return {"title": "", "text": "", "note": "image, OCR not installed", "media": "photo", "date": date}
    return {"title": "", "text": ocr_image(im)[:TEXT_LIMIT], "note": "image read with OCR", "media": "photo", "date": date}


def read_file(path, ocr):
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            return read_pdf(path, ocr)
        if ext == ".docx":
            return read_docx(path)
        if ext == ".pptx":
            return read_pptx(path)
        if ext == ".xlsx":
            return read_xlsx(path)
        if ext in (".txt", ".md", ".csv"):
            with open(path, encoding="utf-8", errors="replace") as f:
                return {"title": "", "text": f.read(TEXT_LIMIT), "note": ""}
        if ext in IMG:
            return read_image(path, ocr)
        if ext in VID:
            return {"title": "", "text": "", "note": "video", "media": "video"}
    except ImportError as e:
        return {"title": "", "text": "", "note": f"could not read (missing package: {e.name})"}
    except Exception as e:
        return {"title": "", "text": "", "note": f"could not read ({type(e).__name__})"}
    return {"title": "", "text": "", "note": "format not readable, sorted by file name"}


# ---------- understanding ----------
@functools.lru_cache(maxsize=1)
def rules():
    return load(RULES, {}).get("subjects", {})


def classify(text, filename):
    low, fn = text.lower(), filename.lower()
    best, score = None, 0
    for name, pats, fpat in TYPE_RULES:
        s = sum(w for rx, w in pats if re.search(rx, low))
        if re.search(fpat, fn):
            s += 3
        if s > score:
            best, score = name, s
    return (best, score) if score >= 4 else (None, score)


def find_subject(text, filename):
    """Returns (subject, how). An explicit 'Subject: X' line wins; otherwise count keyword hits."""
    subjects = rules()
    m = re.search(r"subject(?:\s*name)?\s*:\s*([^\n]{3,80})", text, re.I)
    if m:
        raw = re.split(r"\s+(?:subject\s+teacher|teacher|code|course code)\b", m.group(1), flags=re.I)[0].strip(" :-")
        for name in subjects:
            if name.lower() in raw.lower() or raw.lower() in name.lower() and len(raw) > 4:
                return name, "stated in the file"
        if 3 <= len(raw) <= 60:
            return " ".join(w if w.isupper() else w.capitalize() for w in raw.split()[:5]), "stated in the file"
    low, fn = text.lower(), filename.lower()
    best, score = None, 0
    for name, kws in subjects.items():
        s = 0
        for kw in kws:
            rx = r"\b" + re.escape(kw.lower()) + r"\b"
            s += min(len(re.findall(rx, low)), 15) + (5 if re.search(rx, fn) else 0)
        if s > score:
            best, score = name, s
    return (best, "keywords in the text") if score >= 4 else (None, "")


def issuer_of(text):
    head = text[:900]
    # "Confederation of Indian Industry (CII)": OCR often reads the I's as l's, so rebuild the acronym from the words
    m = re.search(r"((?:[A-Z][a-z]+\s+(?:(?:of|and|for)\s+)?){1,6})\(([A-Za-z]{2,8})\)", head)
    if m:
        initials = "".join(w[0] for w in re.findall(r"\b[A-Z][a-z]+", m.group(1)))
        paren = m.group(2).replace("l", "I").upper()
        return initials if initials.upper() == paren else paren
    m = re.search(r"\(([A-Z]{2,8})\)", head)
    if m:
        return m.group(1)
    low = head.lower()
    for k, v in ISSUERS.items():
        if k in low:
            return v
    return None


def course_of(text):
    flat = re.sub(r"\s+", " ", text)
    flat = re.sub(r"\b(and|for|in|with) Al\b", r"\1 AI", flat)   # OCR reads AI as Al
    m = re.search(r"(?:assessment of|completion of|completed|course (?:on|in)|training (?:on|in)|participation in)[\s_:\-]*"
                  r"((?:the )?[A-Z][^.]{4,90}?)(?=\s+(?i:of duration|with|on \d|dated|from|held)\b|[.]|$)", flat)
    return sanitize(m.group(1), 80) if m else ""


def number_of(pattern, text):
    m = re.search(pattern, text, re.I)
    return str(int(m.group(1))) if m else None


def propose(path, info, ext, mtime=None):
    """Decide type, subject, new name and folder for one file. Returns a dict."""
    stem = os.path.splitext(os.path.basename(path))[0]
    if ext not in READABLE and ext not in LEGACY and ext not in IMG and ext not in VID:     # anything this app can't read
        label = sanitize(ext.lstrip(".").upper(), 12) if ext else "No extension"
        return {"type": "Other file", "subject": "", "name": os.path.basename(path), "confidence": "medium",
                "folder": f"Other file types/{label}", "reason": f"{label} file: same types go in one folder"}
    text = info["text"]
    typ, score = classify(text, stem)
    subject, how = find_subject(text, stem)
    title = info["title"] or first_line_title(text) or tidy_stem(stem)
    out = {"type": typ or "Other", "subject": subject or "", "reason": "", "confidence": "low", "name": tidy_stem(stem), "folder": "_Review"}
    conf = "high" if score >= 6 else "medium"

    if typ in COLLEGE:
        sub = subject or "General"
        if typ == "Assignment":
            n = number_of(r"assignment\s*(?:no\.?|number|#)?\s*[:\-]?\s*0*(\d+)", text + " " + stem)
            name = f"Assignment {n} {sub}" if n else f"Assignment {sub} - {title}"
        elif typ == "Notes":
            n = number_of(r"\bunit[\s\-–:]*0*(\d+)", text[:600] + " " + stem)
            kind = "Unit"
            if not n:
                n, kind = number_of(r"\bchapter\s*0*(\d+)", text[:600] + " " + stem), "Chapter"
            if not n:
                n, kind = number_of(r"\bmodule\s*0*(\d+)", text[:600] + " " + stem), "Module"
            name = f"{kind} {n} Notes {sub}" if n else f"{sub} Notes - {title}"
        elif typ == "Practical":
            n = number_of(r"(?:practical|experiment)\s*(?:no\.?|number)?\s*[:\-]?\s*0*(\d+)", text + " " + stem)
            name = f"Practical {n} {sub}" if n else f"Practical {sub} - {title}"
        elif typ == "Exam":
            name = f"{sub} Question Paper" if subject else f"Question Paper - {title}"
        else:
            name = f"{sub} Syllabus"
        out.update(name=sanitize(name), folder=f"Documents/College/{sanitize(sub)}/{COLLEGE[typ]}")
        out["reason"] = f"looks like {typ.lower()} ({'subject ' + how if subject else 'subject unknown'})"
        out["confidence"] = conf if subject else "medium"
    elif typ == "Certificate":
        issuer, course = issuer_of(text), course_of(text)
        name = "Certificate of " + issuer if issuer else "Certificate - " + title
        if course and issuer:
            name += " - " + course
        out.update(name=sanitize(name), folder="Documents/Certificates", reason="looks like a certificate", confidence=conf)
    elif typ in OTHER_FOLDER:
        out.update(name=sanitize(title if typ != "Resume" else "Resume"), folder="Documents/" + OTHER_FOLDER[typ],
                   reason=f"looks like {typ.lower()}", confidence=conf)
    elif info.get("media") == "tiny":
        out.update(type="Skip", reason="tiny image")
    elif info.get("media") or ext in IMG or ext in VID:
        out.update(media_proposal(path, info, ext, mtime))
    else:
        out["reason"] = info.get("note") or "could not tell what this is"
    return out


def media_proposal(path, info, ext, mtime):
    """Photos, screenshots and videos: no renaming, sorted by kind and year (taken date if the file has one)."""
    base = os.path.basename(path).lower()
    year = time.strftime("%Y", time.localtime(info.get("date") or mtime or time.time()))
    if ext in VID:
        shots = re.search(r"screen[\s_-]*record|screenrecord|recording", base)
        return {"type": "Video", "folder": "Videos/Screen Recordings" if shots else f"Videos/{year}", "name": os.path.basename(path),
                "reason": "video, sorted by year", "confidence": "medium"}
    if re.search(r"screen[\s_-]?shot|screen capture|snip", base):
        return {"type": "Screenshot", "folder": "Images/Screenshots", "name": os.path.basename(path), "reason": "screenshot", "confidence": "medium"}
    if info.get("camera"):
        return {"type": "Photo", "folder": f"Images/Photos/{year}", "name": os.path.basename(path), "reason": "camera photo, sorted by year",
                "confidence": "medium"}
    return {"type": "Image", "folder": f"Images/Other/{year}", "name": os.path.basename(path), "reason": "image with no document text",
            "confidence": "medium"}





# ---------- scanning ----------
MEDIA_TYPES = {"Photo", "Screenshot", "Image", "Video"}


def is_cloud_only(attrs):
    """Windows OneDrive 'online-only' placeholder: reading it would download it."""
    return bool(attrs & CLOUD_ATTRS)


def _isdir(e):
    try:
        return e.is_dir(follow_symlinks=False)
    except OSError:
        return False


def check_source(source):
    source = os.path.abspath(source)
    if not os.path.isdir(source):
        raise ValueError(f"That folder doesn't exist: {source}")
    if any(p.lower() in SYSTEM_DIRS for p in source.split(os.sep)):
        raise ValueError("System folders are never scanned.")
    return source


def clean_sources(sources):
    """Validate, and drop any folder that sits inside another chosen folder (so no file is read twice)."""
    srcs = [check_source(s) for s in (sources if isinstance(sources, (list, tuple)) else [sources]) if str(s).strip()]
    if not srcs:
        raise ValueError("Choose at least one folder or drive.")
    keep = []
    for s in sorted(set(srcs), key=lambda x: len(x)):
        n = os.path.normcase(s).rstrip(os.sep) + os.sep
        if not any(n.startswith(os.path.normcase(k).rstrip(os.sep) + os.sep) for k in keep):
            keep.append(s)
    return keep


def default_dest(srcs):
    s = srcs[0]
    if len(srcs) > 1:
        return os.path.join(os.path.expanduser("~"), "Organized files")
    return os.path.join(s, "Organized") if os.path.dirname(s) == s else s + " (organized)"


def check_dest(dest, srcs):
    if any(p.lower() in SYSTEM_DIRS for p in dest.split(os.sep)):
        raise ValueError("Can't organize into a system folder.")
    if os.path.normcase(dest) in {os.path.normcase(s) for s in srcs}:
        raise ValueError("The destination must be a different folder from the one being scanned.")


def same_volume(a, b):
    try:
        while not os.path.exists(b) and os.path.dirname(b) != b:
            b = os.path.dirname(b)
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return True


def walk(sources, dest, stats, ctl):
    """Yield (path, ext, stat, root) for every file worth a look. App folders, code projects, system folders,
    hidden folders, cloud-only files and unreadable folders are skipped and counted in stats."""
    dest_l = os.path.normcase(os.path.abspath(dest))
    stack = [(s, s) for s in reversed(sources)]
    while stack:
        ctl.check()
        d, root = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            stats["denied"].append(d)
            continue
        files = [e for e in entries if not _isdir(e)]
        if d != root:                      # a folder the user picked is never treated as an app
            names = {e.name.lower() for e in files}
            exts = [os.path.splitext(n)[1] for n in names]
            if names & PROJECT_FILES or any(x in PROJECT_EXT for x in exts):
                stats["project_folders"] += 1
                continue
            if any(x in APP_EXT for x in exts) or exts.count(".exe") >= 5:
                stats["app_folders"] += 1
                continue
        for e in entries:
            if not _isdir(e):
                continue
            n = e.name.lower()
            if n in SKIP_DIRS or n.startswith((".", "$")) or os.path.normcase(e.path) == dest_l or e.is_symlink():
                continue
            try:
                if getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & (0x2 | 0x400):   # hidden or reparse point
                    continue
            except OSError:
                continue
            stack.append((e.path, root))
        for e in files:
            n = e.name.lower()
            if n in SKIP_FILES or n.startswith(("~$", ".")) or n.endswith((".tmp", ".crdownload", ".part")):
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                stats["denied"].append(e.path)
                continue
            if is_cloud_only(getattr(st, "st_file_attributes", 0)):
                stats["cloud_only"] += 1
                continue
            yield e.path, os.path.splitext(n)[1], st, root


def unique_name(dest_root, folder, name, taken):
    stem, ext = os.path.splitext(name)
    room = max(20, MAX_PATH - len(os.path.join(dest_root, folder)) - len(ext) - 8)
    stem = stem[:room].rstrip(" .")
    cand, n = stem + ext, 2
    while os.path.normcase(os.path.join(dest_root, folder, cand)) in taken or os.path.exists(os.path.join(dest_root, folder, cand)):
        cand, n = f"{stem} ({n}){ext}", n + 1
    taken.add(os.path.normcase(os.path.join(dest_root, folder, cand)))
    return cand


def _work(args):
    """Runs in a worker process: read one file and propose a name and folder."""
    path, ext, ocr, mtime = args
    if ocr:
        tesseract_ready()
    info = read_file(path, ocr)
    return {"p": propose(path, info, ext, mtime), "note": info.get("note", "")}


def scan(sources, dest=None, opts=None, progress=None, ctl=None):
    """Find and read files, then write the preview plan. Moves and renames nothing.
    progress(phase, done, total, current); ctl lets the caller pause or stop."""
    opts = {**DEFAULTS, **(opts or {})}
    ctl = ctl or Control()
    prog = progress or (lambda *a: None)
    srcs = clean_sources(sources)
    dest = os.path.abspath(dest or default_dest(srcs))
    check_dest(dest, srcs)
    ocr = tesseract_ready()
    stats = {"denied": [], "cloud_only": 0, "small": 0, "app_folders": 0, "project_folders": 0, "code_files": 0, "found": 0}
    large, cands = [], []
    min_bytes = int(opts["min_kb"]) * 1024
    for path, ext, st, root in walk(srcs, dest, stats, ctl):
        stats["found"] += 1
        if stats["found"] % 250 == 0:
            prog("finding", stats["found"], 0, path)
        heapq.heappush(large, (st.st_size, path))
        if len(large) > 100:
            heapq.heappop(large)
        if st.st_size == 0:
            continue
        if ext in CODE_EXT:
            stats["code_files"] += 1
            continue
        if ext in IMG:
            if st.st_size < min_bytes:
                stats["small"] += 1
                continue
        elif ext in VID:
            if not opts["videos"]:
                continue
        cands.append((path, ext, st.st_size, st.st_mtime, root))

    items, taken = [], set()
    skipped = {"tiny": 0, "photos_off": 0, "unreadable": 0}
    partial = False
    pool = None
    if len(cands) >= 60:
        try:
            pool = ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1), mp_context=multiprocessing.get_context("spawn"))
        except Exception:
            pool = None
    try:
        for i in range(0, len(cands), 48):
            try:
                ctl.check()
            except Cancelled:
                partial = True
                break
            chunk = cands[i:i + 48]
            prog("reading", i, len(cands), os.path.basename(chunk[0][0]))
            args = [(c[0], c[1], ocr, c[3]) for c in chunk]
            try:
                results = list(pool.map(_work, args, chunksize=4)) if pool else [_work(a) for a in args]
            except Exception:                  # a worker died: do this chunk here instead
                results = [_work(a) for a in args]
            for (path, ext, size, mtime, root), r in zip(chunk, results):
                p = r["p"]
                if p["type"] == "Skip":
                    skipped["tiny"] += 1
                    continue
                if p["type"] in ("Photo", "Screenshot", "Image") and not opts["photos"]:
                    skipped["photos_off"] += 1
                    continue
                if r["note"].startswith("could not read"):
                    skipped["unreadable"] += 1
                media = p["type"] in MEDIA_TYPES or p["type"] == "Other file"
                base = os.path.basename(path) if media or p["confidence"] == "low" else p["name"] + ext
                items.append({"id": len(items), "src": path, "source": root, "old_name": os.path.basename(path),
                              "new_name": unique_name(dest, p["folder"], base, taken), "folder": p["folder"], "type": p["type"],
                              "subject": p["subject"], "confidence": p["confidence"], "reason": p["reason"], "note": r["note"],
                              "bytes": size, "mtime": mtime, "approved": p["confidence"] != "low"})
    finally:
        if pool:
            pool.shutdown(wait=False, cancel_futures=True)
    plan = {"source": srcs[0], "sources": srcs, "dest": dest, "created": time.time(), "ocr": ocr, "items": items, "skipped": skipped,
            "scanned": len(cands), "found": stats["found"], "partial": partial, "options": opts,
            "stats": {k: v for k, v in stats.items() if k not in ("denied", "found")} | {"denied": len(stats["denied"])},
            "denied": stats["denied"][:50], "cross_volume": any(not same_volume(s, dest) for s in srcs),
            "large": [{"path": p, "bytes": b, "ext": os.path.splitext(p)[1].lower()} for b, p in sorted(large, reverse=True)]}
    set_plan(plan)
    prog("done", len(cands), len(cands), "")
    return summary()


def export_csv(path):
    plan = get_plan() or {"items": []}
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["current_path", "new_name", "folder", "type", "subject", "confidence", "approved"])
        for i in plan["items"]:
            w.writerow([i["src"], i["new_name"], i["folder"], i["type"], i["subject"], i["confidence"], i["approved"]])


# ---------- the saved plan (kept in memory, saved to disk) ----------
_lock = threading.RLock()
_plan = None
_ix = None
_timer = None


def reset_store():
    global _plan, _ix
    with _lock:
        _plan, _ix = None, None


def get_plan():
    global _plan
    with _lock:
        if _plan is None:
            _plan = load(PLAN)
        return _plan


def save_now():
    with _lock:
        if _plan is None:
            return
        os.makedirs(os.path.dirname(PLAN), exist_ok=True)
        tmp = PLAN + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_plan, f, separators=(",", ":"), ensure_ascii=False)
        os.replace(tmp, PLAN)


def _later():
    global _timer
    with _lock:
        if _timer:
            _timer.cancel()
        _timer = threading.Timer(2.0, save_now)
        _timer.daemon = True
        _timer.start()


def set_plan(plan):
    global _plan, _ix
    with _lock:
        _plan, _ix = plan, None
        save_now()


def _index():
    global _ix
    with _lock:
        if _ix is None:
            _ix = {i["id"]: i for i in (get_plan() or {"items": []})["items"]}
        return _ix


def get_item(i):
    it = _index().get(int(i))
    if not it:
        raise ValueError("Unknown file.")
    return it


def _match(it, f):
    if f.get("type") and it["type"] != f["type"]:
        return False
    if f.get("confidence") and it["confidence"] != f["confidence"]:
        return False
    if f.get("approved") is not None and it["approved"] != f["approved"]:
        return False
    q = (f.get("q") or "").strip().lower()
    return not q or q in f"{it['old_name']} {it['new_name']} {it['folder']} {it['src']}".lower()


def items_page(offset=0, limit=100, flt=None):
    plan = get_plan() or {"items": []}
    flt = flt or {}
    with _lock:
        hit = [i for i in plan["items"] if _match(i, flt)]
    return {"total": len(hit), "items": hit[offset:offset + min(limit, 500)]}


def set_approved(value, ids=None, flt=None):
    plan = get_plan() or {"items": []}
    n = 0
    with _lock:
        idset = set(ids) if ids is not None else None
        for i in plan["items"]:
            if (idset is not None and i["id"] in idset) or (idset is None and _match(i, flt or {})):
                if i["approved"] != bool(value):
                    i["approved"] = bool(value)
                    n += 1
    _later()
    return n


def edit_item(i, name=None, folder=None):
    it = get_item(i)
    with _lock:
        if name is not None:
            ext = os.path.splitext(it["src"])[1]
            nm = sanitize(name, 160)
            it["new_name"] = nm if nm.lower().endswith(ext.lower()) else nm + ext
        if folder is not None:
            it["folder"] = "/".join(clean_folder(folder))
    _later()
    return it


# ---------- applying ----------
def clean_folder(folder):
    parts = [p for p in re.split(r"[\\/]+", folder or "") if p.strip()]
    if not parts or len(parts) > 6 or any(p.strip() in (".", "..") or re.match(r"^[A-Za-z]:$", p.strip()) for p in parts):
        raise ValueError("Folder not allowed: " + str(folder))
    return [sanitize(p) for p in parts]


def apply_plan(progress=None, ctl=None):
    """Move every ticked file. Stoppable: whatever already moved is logged, so Undo still works."""
    ctl, prog = ctl or Control(), progress or (lambda *a: None)
    plan = get_plan()
    if not plan:
        raise ValueError("Nothing to apply. Scan first.")
    root = os.path.abspath(plan["dest"])
    todo = [i for i in plan["items"] if i["approved"]]
    taken, moves, errors, stopped = set(), [], [], False
    try:
        for n, it in enumerate(todo):
            prog("moving", n, len(todo), it["old_name"])
            ctl.check()
            src = it["src"]
            try:
                if not os.path.isfile(src):
                    raise FileNotFoundError("file is no longer there")
                folder = os.path.join(*clean_folder(it["folder"]))
                target_dir = os.path.abspath(os.path.join(root, folder))
                if os.path.commonpath([root, target_dir]) != root:
                    raise ValueError("outside the destination folder")
                os.makedirs(target_dir, exist_ok=True)
                name = unique_name(root, folder, sanitize(it["new_name"], 160), taken)
                target = os.path.join(target_dir, name)
                shutil.move(src, target)
                moves.append({"src": src, "dest": target, "id": it["id"]})
            except Exception as ex:
                errors.append({"file": it["old_name"], "error": str(ex)})
    except Cancelled:
        stopped = True
    run = None
    if moves:
        os.makedirs(RUNS, exist_ok=True)
        run = time.strftime("%Y%m%d-%H%M%S")
        save(os.path.join(RUNS, run + ".json"), {"run": run, "dest": root, "moves": moves, "undone": False})
        log = os.path.join(root, "move_log.csv")
        new = not os.path.exists(log)
        with open(log, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "old_path", "new_path"])
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            for m in moves:
                w.writerow([stamp, m["src"], m["dest"]])
        done = {m["id"] for m in moves}
        _remap_dups({m["src"]: m["dest"] for m in moves})
        with _lock:
            plan["items"] = [i for i in plan["items"] if i["id"] not in done]
            global _ix
            _ix = None
        save_now()
    prog("done", len(todo), len(todo), "")
    return {"moved": len(moves), "errors": errors[:50], "error_count": len(errors), "run": run, "stopped": stopped}


# ---------- duplicates ----------
def in_onedrive(path):
    return "onedrive" in path.lower()


def _clear_dups(plan):
    for it in plan["items"]:
        if it.pop("dup", None) is not None and it.pop("dup_off", False):
            it["approved"] = it["confidence"] != "low"
    plan["dups"] = []


def find_duplicates(progress=None, ctl=None):
    """Find exact copies among the scanned files. Only the best copy of each set stays ticked, so the
    sorted folders hold one copy and there is no separate duplicates folder. Nothing is deleted here."""
    import orgdupes
    ctl, prog = ctl or Control(), progress or (lambda *a: None)
    plan = get_plan()
    if not plan:
        raise ValueError("Scan first.")
    with _lock:
        _clear_dups(plan)
        files = [(i["id"], i["src"], i["bytes"]) for i in plan["items"]]
    sets = orgdupes.find_exact(files, prog, ctl.check)
    with _lock:
        by_id = {i["id"]: i for i in plan["items"]}
        for gid, ids in enumerate(sets):
            mem = [by_id[x] for x in ids]
            keeper = min(mem, key=lambda i: orgdupes.keeper_rank(i["src"], i["mtime"]))
            plan["dups"].append({"gid": gid, "kind": "exact", "bytes": keeper["bytes"], "keeper": keeper["id"],
                                 "members": [{"id": i["id"], "src": i["src"], "bytes": i["bytes"], "mtime": i["mtime"]} for i in mem]})
            for i in mem:
                i["dup"] = gid
                if i is not keeper and i["approved"]:
                    i["approved"], i["dup_off"] = False, True
        in_sets = {i["id"] for i in plan["items"] if i.get("dup") is not None}
        docs = [(i["id"], i["src"]) for i in plan["items"] if i["id"] not in in_sets and os.path.splitext(i["src"])[1].lower() in READABLE]
    near_in = []
    for n, (fid, path) in enumerate(docs):         # read the text of each remaining document (first pages only)
        ctl.check()
        prog("reading text", n, len(docs), os.path.basename(path))
        text = read_file(path, False).get("text", "")
        if text:
            near_in.append((fid, text))
    near = orgdupes.find_near(near_in, 0.85, prog, ctl.check)
    with _lock:
        by_id = {i["id"]: i for i in plan["items"]}
        for ids, sim in near:
            gid = len(plan["dups"])
            mem = [by_id[x] for x in ids]
            keeper = min(mem, key=lambda i: orgdupes.keeper_rank(i["src"], i["mtime"]))
            plan["dups"].append({"gid": gid, "kind": "near", "similarity": sim, "bytes": keeper["bytes"], "keeper": keeper["id"],
                                 "members": [{"id": i["id"], "src": i["src"], "bytes": i["bytes"], "mtime": i["mtime"]} for i in mem]})
            for i in mem:
                i["dup"] = gid
                if i is not keeper and i["approved"]:
                    i["approved"], i["dup_off"] = False, True
    save_now()
    prog("done", 1, 1, "")
    return dup_summary()


def dup_summary():
    plan = get_plan() or {}
    groups = plan.get("dups") or []
    extra = sum(g["bytes"] * (len(g["members"]) - 1) for g in groups)
    return {"sets": len(groups), "extra_files": sum(len(g["members"]) - 1 for g in groups), "extra_bytes": extra,
            "checked": "dups" in plan}


def dup_page(offset=0, limit=20):
    plan = get_plan() or {}
    groups = sorted(plan.get("dups") or [], key=lambda g: -g["bytes"] * (len(g["members"]) - 1))
    page = []
    for g in groups[offset:offset + min(limit, 100)]:
        page.append({**g, "members": [{**m, "exists": os.path.isfile(m["src"]), "onedrive": in_onedrive(m["src"]),
                                       "name": os.path.basename(m["src"])} for m in g["members"]]})
    return {"total": len(groups), "groups": page, **dup_summary()}


def _group(gid):
    g = next((g for g in (get_plan() or {}).get("dups", []) if g["gid"] == int(gid)), None)
    if not g:
        raise ValueError("That duplicate set no longer exists.")
    return g


def set_keeper(gid, item_id):
    with _lock:
        g = _group(gid)
        item_id = int(item_id)
        if item_id not in {m["id"] for m in g["members"]}:
            raise ValueError("That file is not in this set.")
        by_id = _index()
        old = by_id.get(g["keeper"])
        new = by_id.get(item_id)
        g["keeper"] = item_id
        if old and old is not new and old.get("dup") == g["gid"] and old["approved"]:
            old["approved"], old["dup_off"] = False, True
        if new:
            new["approved"] = new.pop("dup_off", False) or new["approved"]
    _later()
    return g


def _trash(path):
    try:
        from send2trash import send2trash
    except ImportError:
        raise ValueError("Recycle Bin support is missing. Run setup again (it installs send2trash).")
    send2trash(os.path.abspath(path))


def delete_copy(gid, item_id, ack_onedrive=False):
    """Send one extra copy to the Recycle Bin. Never the kept file, and never if the kept file is missing."""
    with _lock:
        g = _group(gid)
        item_id = int(item_id)
        if item_id == g["keeper"]:
            raise ValueError("That is the copy being kept. Choose 'Keep this one instead' on another copy first.")
        m = next((m for m in g["members"] if m["id"] == item_id), None)
        keep = next((m for m in g["members"] if m["id"] == g["keeper"]), None)
        if not m or not keep:
            raise ValueError("That file is not in this set.")
        if not os.path.isfile(keep["src"]):
            raise ValueError("The copy being kept is no longer where it was, so nothing was deleted.")
        if in_onedrive(m["src"]) and not ack_onedrive:
            raise ValueError("This file is in OneDrive. Deleting it also removes it from your other devices and the OneDrive website.")
        if os.path.isfile(m["src"]):
            _trash(m["src"])
        g["members"] = [x for x in g["members"] if x["id"] != item_id]
        plan = get_plan()
        plan["items"] = [i for i in plan["items"] if i["id"] != item_id]
        global _ix
        _ix = None
        if len(g["members"]) < 2:
            plan["dups"] = [x for x in plan["dups"] if x["gid"] != g["gid"]]
            for i in plan["items"]:
                if i.get("dup") == g["gid"]:
                    i.pop("dup", None)
                    i.pop("dup_off", None)
    _later()
    return m["bytes"]


def delete_extras(gid, ack_onedrive=False):
    with _lock:
        g = _group(gid)
        ids = [m["id"] for m in g["members"] if m["id"] != g["keeper"]]
    freed, n = 0, 0
    for i in ids:
        try:
            freed += delete_copy(gid, i, ack_onedrive)
            n += 1
        except ValueError:
            if n == 0:
                raise
            break
    return {"deleted": n, "bytes": freed}


def dup_path(item_id):
    for g in (get_plan() or {}).get("dups", []):
        for m in g["members"]:
            if m["id"] == int(item_id):
                return m["src"]
    raise ValueError("Unknown file.")


def _remap_dups(mapping):
    """After files move (or move back), keep each duplicate set pointing at the files' real locations."""
    plan = get_plan()
    if not plan:
        return
    with _lock:
        for g in plan.get("dups", []):
            for m in g["members"]:
                if m["src"] in mapping:
                    m["src"] = mapping[m["src"]]


def last_run():
    if not os.path.isdir(RUNS):
        return None
    for f in sorted(os.listdir(RUNS), reverse=True):
        r = load(os.path.join(RUNS, f))
        if r and not r.get("undone"):
            return os.path.join(RUNS, f), r
    return None


def undo_last(progress=None, ctl=None):
    ctl, prog = ctl or Control(), progress or (lambda *a: None)
    found = last_run()
    if not found:
        raise ValueError("There is nothing to undo.")
    path, run = found
    back, left, stopped = 0, [], False
    todo = list(reversed(run["moves"]))
    for n, m in enumerate(todo):
        try:
            ctl.check()
        except Cancelled:
            stopped, left = True, left + todo[n:]
            break
        prog("restoring", n, len(todo), os.path.basename(m["dest"]))
        if os.path.isfile(m["dest"]) and not os.path.exists(m["src"]):
            os.makedirs(os.path.dirname(m["src"]), exist_ok=True)
            shutil.move(m["dest"], m["src"])
            _remap_dups({m["dest"]: m["src"]})
            back += 1
        else:
            left.append(m)
    for d, _, _ in os.walk(run["dest"], topdown=False):   # remove folders this run left empty
        if d != run["dest"] and not os.listdir(d):
            os.rmdir(d)
    run["moves"], run["undone"] = list(reversed(left)), not left
    save(path, run)
    return {"restored": back, "skipped": [os.path.basename(m["dest"]) for m in left][:50], "skipped_count": len(left), "stopped": stopped}


def summary():
    plan = get_plan()
    run = last_run()
    out = {"missing": missing_packages(), "python": sys.executable, "plan": bool(plan), "can_undo": bool(run), "undo_count": len(run[1]["moves"]) if run else 0, "ocr": tesseract_ready()}
    if plan:
        by_type, by_conf, ok, ok_bytes = {}, {}, 0, 0
        with _lock:
            for i in plan["items"]:
                by_type[i["type"]] = by_type.get(i["type"], 0) + 1
                by_conf[i["confidence"]] = by_conf.get(i["confidence"], 0) + 1
                if i["approved"]:
                    ok += 1
                    ok_bytes += i["bytes"]
        out.update(items=len(plan["items"]), approved=ok, approved_bytes=ok_bytes, by_type=by_type, by_conf=by_conf,
                   sources=plan.get("sources", [plan.get("source")]), dest=plan["dest"], skipped=plan.get("skipped", {}),
                   stats=plan.get("stats", {}), denied=plan.get("denied", [])[:20], partial=plan.get("partial", False),
                   cross_volume=plan.get("cross_volume", False), scanned=plan.get("scanned", 0), found=plan.get("found", 0),
                   plan_ocr=plan.get("ocr", False), dups=dup_summary())
    return out


def large_files():
    return (get_plan() or {}).get("large", [])


def missing_packages():
    """Packages this computer's Python is missing (the app was probably started outside the .venv)."""
    import importlib.util
    need = {"pymupdf": "pymupdf", "docx": "python-docx", "pptx": "python-pptx", "openpyxl": "openpyxl", "PIL": "pillow", "send2trash": "send2trash"}
    return [pip for mod, pip in need.items() if importlib.util.find_spec(mod) is None]


def list_drives():
    """Drives (Windows) or common folders (Mac/Linux) to offer as one-click scan targets."""
    out = []
    if os.name == "nt":
        import ctypes
        import string
        bits = ctypes.windll.kernel32.GetLogicalDrives()
        for n, letter in enumerate(string.ascii_uppercase):
            if bits >> n & 1:
                root = f"{letter}:\\"
                kind = {2: "Removable", 3: "Fixed"}.get(ctypes.windll.kernel32.GetDriveTypeW(root))
                if kind:
                    try:
                        u = shutil.disk_usage(root)
                        out.append({"path": root, "kind": kind, "total": u.total, "free": u.free})
                    except OSError:
                        pass
    else:
        home = os.path.expanduser("~")
        for sub in ("", "Documents", "Downloads", "Desktop", "Pictures"):
            p = os.path.join(home, sub) if sub else home
            if os.path.isdir(p):
                out.append({"path": p, "kind": "Folder", "total": 0, "free": 0})
    return out
