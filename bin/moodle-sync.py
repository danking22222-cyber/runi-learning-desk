#!/usr/bin/python3 -I
# Read-only. Collects the full text of everything Moodle shows for the given courses
# (slides, documents, announcements, assignments, quizzes, page texts) into JSON documents
# for the "ask Moodle" library of the learning desk.
#   moodle-sync.py [--stage DIR] <moodleCourseId> [<moodleCourseId> ...]
# --stage DIR copies every changed shard into DIR and adds "paths": {id: full path of the copy} to the output
# (the bot can only upload files its own session may read).
# Also reads the student's own files from ~/.runi-desk/syllabi/<moodleCourseId>/ (syllabi that are not on Moodle).
# Packs the text into a few small shards, ~/.runi-desk/library/shards/<id>.json, ready to be written to the
# site's database (collection "library"), and prints one JSON line:
#   {"changed": [...shard ids], "removed": [...shard ids], "docs": n, "notext": [...titles], "failed": [...titles]}
# "changed" keeps listing a shard until moodle-sync.py --done is run (after the site was updated).
import sys, os, re, json, html, hashlib, subprocess, tempfile, zipfile, shutil, time, gzip, base64
import xml.etree.ElementTree as ET

for _s in (sys.stdout, sys.stderr):   # Hebrew output on Windows, whose console default is not UTF-8 (-I ignores PYTHONIOENCODING)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

D = os.path.expanduser("~/.runi-desk")
MAC = sys.platform == "darwin"
WIN = os.name == "nt"

def sh(name):
    """command line for one of the bash helpers (Windows cannot run a .sh file directly)"""
    path = os.path.join(D, name)
    return [shutil.which("bash") or "bash", path] if WIN else [path]

CURL = "/usr/bin/curl" if MAC else (shutil.which("curl") or "curl")
LIB = os.path.join(D, "library")
SHARDS = os.path.join(LIB, "shards")
MAN = os.path.join(LIB, "manifest.json")
CAP = 600000           # characters kept from one document
SLICE = 225000         # characters in one database document
MAXFILE = 60 * 1024 * 1024
os.makedirs(SHARDS, mode=0o700, exist_ok=True)

def load():
    try:
        return json.load(open(MAN, encoding="utf-8"))
    except Exception:
        return {"files": {}, "shards": {}, "pending": [], "gone": [], "l2": []}

man = load()
for k, v in (("files", {}), ("shards", {}), ("pending", []), ("gone", []), ("l2", [])):
    man.setdefault(k, v)
man.pop("docs", None)

def save():
    tmp = MAN + ".tmp"
    json.dump(man, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, MAN)

if sys.argv[1:] == ["--done"]:
    gone = set(man["gone"])
    man["l2"] = sorted((set(man["l2"]) | set(man["pending"])) - gone)
    man["pending"], man["gone"] = [], []
    save()
    print('{"ok": true}')
    sys.exit(0)

argv, stage = sys.argv[1:], None
if "--stage" in argv:
    i = argv.index("--stage")
    if i + 1 >= len(argv):
        sys.exit("usage: moodle-sync.py [--stage DIR] <moodleCourseId> ...")
    stage = os.path.abspath(argv[i + 1])
    del argv[i:i + 2]
courses = [c for c in argv if c.isdigit()]
if not courses:
    sys.exit("usage: moodle-sync.py [--stage DIR] <moodleCourseId> ...")

def ws(fn, *args):
    p = subprocess.run(sh("moodle.sh") + [fn, *args], capture_output=True, timeout=120)
    try:
        r = json.loads(p.stdout.decode("utf-8"))
    except Exception:
        raise SystemExit('{"error": "moodle-unavailable"}')
    if isinstance(r, dict) and r.get("errorcode") in ("invalidtoken", "nokey"):
        raise SystemExit('{"error": "%s"}' % r["errorcode"])
    return r

def text_of(s):
    s = re.sub(r"(?i)<(br|/p|/div|/li|/tr|/h\d)[^>]*>", "\n", s or "")
    s = re.sub(r'(?i)<a [^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', r"\2 (\1)", s, flags=re.S)
    return clean(html.unescape(re.sub(r"<[^>]+>", " ", s)))

def clean(s):
    s = s.replace("\x00", "").replace("‏", "").replace("‎", "").replace("\r", "\n")
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r" ?\n ?", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()

def day(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else ""

def when(ts):
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts)) if ts else ""

# ---------- text out of files, with what macOS already has ----------
JXA = """ObjC.import('Quartz');ObjC.import('Foundation');
function run(a){var d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0]));if(!d||d.isNil&&d.isNil())return '';
var o=[];var n=Math.min(Number(d.pageCount),400);for(var i=0;i<n;i++){var s=d.pageAtIndex(i).string;o.push('[עמוד '+(i+1)+'] '+(s.isNil&&s.isNil()?'':ObjC.unwrap(s)));}return o.join('\\n');}"""

# a plain copy of a file that is open for reading and copying, for the second reader
JXA_COPY = """ObjC.import('Quartz');ObjC.import('Foundation');
function run(a){var d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0]));if(d.isNil()||d.isLocked||!d.allowsCopying)return 'no';
var n=$.PDFDocument.alloc.init;var c=Math.min(Number(d.pageCount),400);for(var i=0;i<c;i++)n.insertPageAtIndex(d.pageAtIndex(i),i);return n.writeToFile($(a[1]))?'ok':'no';}"""

def quality(s):
    """share of Hebrew words that look whole (scrambled text falls apart into one or two letters)"""
    h = re.findall(r"[א-ת]+", s)
    return (sum(len(w) > 2 for w in h) / len(h)) if len(h) >= 30 else 1.0

def pdftext(src):
    r = subprocess.run([sys.executable, "-I", os.path.join(D, "pdftext.py"), src], capture_output=True, timeout=240)
    return r.stdout.decode("utf-8", "replace")

def pdf(p):
    if not MAC:                      # no PDFKit outside macOS: the reader that needs nothing
        try:
            return pdftext(p)
        except subprocess.TimeoutExpired:
            return ""
    r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", JXA, p], capture_output=True, timeout=240)
    a = r.stdout.decode("utf-8", "replace")
    if quality(a) >= 0.72:
        return a
    cp = p + ".plain.pdf"
    try:
        r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", JXA_COPY, p, cp], capture_output=True, timeout=240)
        src = cp if r.stdout.strip() == b"ok" and os.path.exists(cp) else p
        b = pdftext(src)
    except subprocess.TimeoutExpired:
        b = ""
    finally:
        if os.path.exists(cp):
            os.remove(cp)
    # take it only when it kept the text and reads better
    return b if len(re.findall(r"[א-ת]", b)) > 0.7 * len(re.findall(r"[א-ת]", a)) and quality(b) > quality(a) + 0.05 else a

def pptx(p):
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    out = []
    with zipfile.ZipFile(p) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        for n in sorted(names, key=lambda x: int(re.search(r"\d+", x).group())):
            num = re.search(r"slide(\d+)", n).group(1)
            paras = []
            for para in ET.fromstring(z.read(n)).iter(A + "p"):
                t = "".join(x.text or "" for x in para.iter(A + "t")).strip()
                if t:
                    paras.append(t)
            if paras:
                out.append("[שקף %s] " % num + "\n".join(paras))
    return "\n\n".join(out)

def docx(p):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(p) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in para.iter(W + "t")) for para in root.iter(W + "p"))

def odt(p):
    with zipfile.ZipFile(p) as z:
        root = ET.fromstring(z.read("content.xml"))
    T = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    return "\n".join("".join(x.itertext()) for x in root.iter() if x.tag in (T + "p", T + "h"))

RTF_SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer", "headerl", "headerr", "footerl", "footerr",
            "listtable", "listoverridetable", "rsidtbl", "generator", "themedata", "colorschememapping", "latentstyles",
            "datastore", "xmlnstbl", "object", "fldinst", "bkmkstart", "bkmkend"}

def rtf(p):
    """plain text of an RTF file, without macOS's textutil (Hebrew as \\'xx bytes of the document's code page, or \\uN)"""
    s = open(p, "rb").read().decode("latin-1")
    m = re.search(r"\\ansicpg(\d+)", s)
    cp = "cp1255" if "\\fcharset177" in s else "cp" + (m.group(1) if m else "1252")
    try:
        b"".decode(cp)
    except LookupError:
        cp = "cp1252"
    out, pend, stack = [], bytearray(), []
    skip, uc, drop = False, 1, 0
    def flush():
        if pend:
            out.append(pend.decode(cp, "replace"))
            pend.clear()
    for m in re.finditer(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", s):
        word, arg, hexb, sym, brace, txt = m.groups()
        if brace == "{":
            stack.append((skip, uc))
            continue
        if brace == "}":
            flush()
            if stack:
                skip, uc = stack.pop()
            continue
        if skip or not (word or hexb or sym or txt):
            continue
        if drop and (hexb or txt):           # the characters after \uN are its fallback for old readers
            if hexb:
                drop -= 1
                continue
            n = min(drop, len(txt))
            drop, txt = drop - n, txt[n:]
            if not txt:
                continue
        if hexb:
            pend.append(int(hexb, 16))
            continue
        flush()
        if word:
            if word in RTF_SKIP:
                skip = True
            elif word == "uc":
                uc = int(arg or 1)
            elif word == "u":
                n = int(arg or 0)
                out.append(chr(n + 65536 if n < 0 else n))
                drop = uc
            elif word in ("par", "line", "row", "sect", "page"):
                out.append("\n")
            elif word in ("tab", "cell"):
                out.append("\t")
        elif sym:
            if sym == "*":
                skip = True
            elif sym in "\\{}":
                out.append(sym)
            elif sym == "~":
                out.append(" ")
            elif sym in "\r\n":                 # a backslash before a line break is a paragraph break
                out.append("\n")
        else:
            out.append(txt)
    flush()
    return "".join(out)

def textutil(p):
    if not MAC:                      # textutil is macOS only; old binary .doc files are skipped elsewhere
        ext = p.lower().rsplit(".", 1)[-1]
        return {"docx": docx, "odt": odt, "rtf": rtf}.get(ext, lambda _: "")(p)
    r = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout", p], capture_output=True, timeout=120)
    return r.stdout.decode("utf-8", "replace")

def extract(p, name):
    ext = name.lower().rsplit(".", 1)[-1]
    try:
        if ext == "pdf":
            return clean(pdf(p))
        if ext == "pptx":
            return clean(pptx(p))
        if ext in ("docx", "doc", "rtf", "odt"):
            return clean(textutil(p))
        if ext in ("txt", "md", "csv"):
            return clean(open(p, encoding="utf-8", errors="replace").read())
        if ext in ("html", "htm"):
            return text_of(open(p, encoding="utf-8", errors="replace").read())
    except Exception:
        return ""
    return None  # not a text format

def words(s):
    return len(re.findall(r"\w\w+", re.sub(r"\[(עמוד|שקף) \d+\]", "", s or "")))

# ---------- collecting ----------
library, notext, failed = {}, [], []

def put(key, course, kind, title, text, url="", date=""):
    text = (text or "").strip()
    if not text:
        return
    library.setdefault(course, {})[key] = {"k": kind, "t": title, "u": url, "d": date, "x": text[:CAP]}

def kind_of(title):
    t = title.lower()
    if re.search(r"סילבוס|syllabus|תכנון סמסטר|לוז", t):
        return "syllabus"
    if re.search(r"מועד [אב]|מבחן|test|בוחן|שאלות חזרה", t):
        return "exam"
    if re.search(r"תרגיל|תרגול|פתרון|פיתרון", t):
        return "exercise"
    if re.search(r"מצגת|\.pptx?$|הרצאה|פרק \d", t):
        return "slides"
    return "material"

def moodle_file(course, f, title, url, kind=None):
    name, furl = f.get("filename", ""), f.get("fileurl", "")
    stamp = "%s/%s" % (f.get("timemodified"), f.get("filesize"))
    key = re.sub(r"\?.*", "", furl)
    cached = man["files"].get(key)
    if cached and cached["stamp"] == stamp:
        txt = open(os.path.join(LIB, cached["txt"]), encoding="utf-8").read() if cached["txt"] else ""
    else:
        if name.lower().rsplit(".", 1)[-1] not in ("pdf", "pptx", "docx", "doc", "rtf", "odt", "txt", "md", "csv", "html", "htm"):
            return
        if (f.get("filesize") or 0) > MAXFILE:
            failed.append(title)
            return
        tmp = tempfile.mkdtemp(prefix="runi-")
        try:
            local = os.path.join(tmp, "f." + name.rsplit(".", 1)[-1])
            p = subprocess.run(sh("moodle-file.sh") + [furl, local], capture_output=True, timeout=300)
            if p.returncode or not os.path.exists(local):
                failed.append(title)
                return
            txt = extract(local, name) or ""
        except subprocess.TimeoutExpired:
            failed.append(title)
            return
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if words(txt) < (15 if name.lower().endswith(("pdf", "pptx")) else 3):
            txt = ""
        rel = ""
        if txt:
            rel = "txt-" + hashlib.sha1(key.encode()).hexdigest()[:16]
            open(os.path.join(LIB, rel), "w", encoding="utf-8").write(txt)
        man["files"][key] = {"stamp": stamp, "txt": rel}
        save()
    if not txt:
        notext.append(title)
        return
    put(key, course, kind or kind_of(title + " " + name), title, txt, url, day(f.get("timemodified")))

idx = {c: i for i, c in enumerate(courses)}
ids = ["courseids[%d]=%s" % (i, c) for c, i in idx.items()]

for c in courses:
    info = []
    sections = ws("core_course_get_contents", "courseid=" + c)
    if not isinstance(sections, list):
        raise SystemExit('{"error": "course-%s"}' % c)
    for s in sections:
        st = text_of(s.get("summary"))
        line = "יחידה: " + s.get("name", "") + (("\n" + st) if st else "")
        mods = []
        for m in s.get("modules", []):
            mname, murl = m.get("name", "").strip(), m.get("url", "")
            mdesc = text_of(m.get("description"))
            if m["modname"] in ("lti", "attendance"):
                mods.append("- " + mname)
                continue
            mods.append("- " + mname + ((": " + mdesc[:1500]) if mdesc and mdesc != mname else ""))
            files = [x for x in m.get("contents", []) if x.get("type") == "file"]
            if m["modname"] == "url":
                for x in m.get("contents", []):
                    if str(x.get("fileurl", "")).startswith("http"):
                        mods[-1] += " (" + x["fileurl"] + ")"
            for f in files:
                title = mname if len(files) == 1 else mname + " · " + f.get("filename", "")
                moodle_file(c, f, title, murl)
        if st or mods:
            info.append(line + "\n" + "\n".join(mods))
    put("info", c, "info", "מבנה דף הקורס במודל", "\n\n".join(info), "", "")

forums = ws("mod_forum_get_forums_by_courses", *ids)
for f in forums if isinstance(forums, list) else []:
    page = 0
    while page < 10:
        d = ws("mod_forum_get_forum_discussions", "forumid=%s" % f["id"], "page=%d" % page, "perpage=50")
        ds = d.get("discussions", []) if isinstance(d, dict) else []
        for x in ds:
            c = str(f["course"])
            url = re.sub(r"/webservice.*", "", "") or ""
            base = open(os.path.join(D, "moodle-base")).read().strip()
            url = "%s/mod/forum/discuss.php?d=%s" % (base, x.get("discussion"))
            body = text_of(x.get("message"))
            put("forum-%s" % x.get("discussion"), c, "announcement", x.get("name", ""),
                "הודעה מאת %s, %s\n%s" % (x.get("userfullname", ""), when(x.get("created") or x.get("timemodified")), body), url, day(x.get("created") or x.get("timemodified")))
            for a in x.get("attachments", []) or []:
                moodle_file(c, a, "%s (צורף להודעה: %s)" % (a.get("filename", ""), x.get("name", "")), url)
        if len(ds) < 50:
            break
        page += 1

asg = ws("mod_assign_get_assignments", *ids)
for c in asg.get("courses", []) if isinstance(asg, dict) else []:
    for a in c.get("assignments", []):
        base = open(os.path.join(D, "moodle-base")).read().strip()
        url = "%s/mod/assign/view.php?id=%s" % (base, a.get("cmid"))
        g = a.get("grade")
        t = ["מטלה: " + a.get("name", "")]
        if a.get("allowsubmissionsfromdate"): t.append("נפתחת: " + when(a["allowsubmissionsfromdate"]))
        if a.get("duedate"): t.append("להגשה עד: " + when(a["duedate"]))
        if a.get("cutoffdate"): t.append("נסגרת סופית: " + when(a["cutoffdate"]))
        if isinstance(g, (int, float)) and g > 0: t.append("ציון מרבי: %s" % g)
        t.append(text_of(a.get("intro")))
        put("assign-%s" % a.get("cmid"), str(c["id"]), "assignment", a.get("name", ""), "\n".join(t), url, day(a.get("duedate")))
        for x in a.get("introattachments", []) or []:
            moodle_file(str(c["id"]), x, "%s · %s" % (a.get("name", ""), x.get("filename", "")), url, "assignment")

qz = ws("mod_quiz_get_quizzes_by_courses", *ids)
for q in qz.get("quizzes", []) if isinstance(qz, dict) else []:
    base = open(os.path.join(D, "moodle-base")).read().strip()
    t = ["בוחן במודל: " + q.get("name", "")]
    if q.get("timeopen"): t.append("נפתח: " + when(q["timeopen"]))
    if q.get("timeclose"): t.append("נסגר: " + when(q["timeclose"]))
    if q.get("timelimit"): t.append("משך: %d דקות" % (q["timelimit"] // 60))
    if q.get("attempts"): t.append("מספר ניסיונות: %s" % q["attempts"])
    t.append(text_of(q.get("intro")))
    put("quiz-%s" % q.get("id"), str(q["course"]), "assignment", q.get("name", ""), "\n".join(t), "%s/mod/quiz/view.php?id=%s" % (base, q.get("coursemodule")), day(q.get("timeclose")))

# official syllabi: an open university site; the section numbers come from the links on the Moodle course pages
# (~/.runi-desk/syllabus-links.json: {"<moodleCourseId>": ["<SectionIDC>", ...]})
try:
    links = json.load(open(os.path.join(D, "syllabus-links.json"), encoding="utf-8"))
except Exception:
    links = {}
SYL = "https://syllabus.runi.ac.il/pdf/renderdocument?SectionIDC="
for c in courses:
    for i, sid in enumerate(x for x in links.get(c, []) if str(x).isdigit()):
        url = SYL + str(sid)
        keep = os.path.join(LIB, "syl-%s.pdf" % sid)
        tmp = keep + ".new"
        # the server answers 301 with the file itself as the body, so redirects are not followed
        subprocess.run([CURL, "-sS", "--proto", "=https", "--max-time", "60", "-o", tmp, url], capture_output=True)
        if os.path.exists(tmp) and open(tmp, "rb").read(5) == b"%PDF-":
            os.replace(tmp, keep)          # otherwise the last good copy stays
        elif os.path.exists(tmp):
            os.remove(tmp)
        txt = extract(keep, "s.pdf") if os.path.exists(keep) else ""
        if txt and words(txt) >= 15:
            put("syllabus-%s" % sid, c, "syllabus", "סילבוס רשמי" + (" (קבוצה %d)" % (i + 1) if len(links[c]) > 1 else ""), txt, url, "")
        else:
            notext.append("סילבוס " + str(sid))

# the student's own files, for syllabi that are not on Moodle
own = os.path.join(D, "syllabi")
for c in courses:
    folder = os.path.join(own, c)
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.startswith("."):
            continue
        p = os.path.join(folder, name)
        txt = extract(p, name) if os.path.isfile(p) else None
        if txt and words(txt) >= 15:
            put("own-" + name, c, "syllabus", name, txt, "", day(os.path.getmtime(p)))
        else:
            notext.append(name)

# pack: "<course>-0" holds the short official texts (always read by the site), the rest holds the materials
CORE = ("announcement", "assignment", "info", "syllabus")
shards = {}

def pack(c, name, docs):
    if not docs:
        return
    raw = json.dumps([docs[k] for k in sorted(docs)], ensure_ascii=False, sort_keys=True).encode("utf-8")
    b = base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode()
    parts = [b[i:i + SLICE] for i in range(0, len(b), SLICE)]
    for i, part in enumerate(parts):
        shards["m%s-%s-%d" % (c, name, i)] = {"courseId": "m" + c, "set": name, "part": i, "parts": len(parts), "data": part}

for c, docs in library.items():
    pack(c, "core", {k: v for k, v in docs.items() if v["k"] in CORE})
    pack(c, "mat", {k: v for k, v in docs.items() if v["k"] not in CORE})

# a failed download must never shrink the library: that course is kept as it was until the next run
bad = bool(failed)
for sid, doc in shards.items():
    raw = json.dumps(doc, ensure_ascii=False, sort_keys=True)
    h = hashlib.sha1(raw.encode()).hexdigest()
    if bad and "-mat-" in sid and sid.rsplit("-", 1)[0] + "-0" in man["shards"]:
        continue
    path = os.path.join(SHARDS, sid + ".json")
    if man["shards"].get(sid) != h or not os.path.exists(path):
        open(path, "w", encoding="utf-8").write(raw)
        man["shards"][sid] = h
        if sid not in man["pending"]:
            man["pending"].append(sid)
if not bad:
    for sid in [s for s in man["shards"] if s not in shards and s.split("-")[0][1:] in idx]:
        del man["shards"][sid]
        if os.path.exists(os.path.join(SHARDS, sid + ".json")):
            os.remove(os.path.join(SHARDS, sid + ".json"))
        if sid in man["pending"]:
            man["pending"].remove(sid)
        if sid not in man["gone"]:
            man["gone"].append(sid)
# library2 migration: every shard not yet written there is pending, so the first run moves everything and partial runs recover
man["l2"] = [s for s in man["l2"] if s in man["shards"]]
for sid in sorted(man["shards"]):
    if sid not in man["l2"] and sid not in man["pending"]:
        man["pending"].append(sid)
save()
man["pending"] = [s for s in man["pending"] if os.path.exists(os.path.join(SHARDS, s + ".json"))]
save()
meta = {}
for sid in sorted(man["pending"]):
    try:
        with open(os.path.join(SHARDS, sid + ".json"), encoding="utf-8") as f:
            src = json.load(f)
    except Exception:
        continue
    meta[sid] = {k: src.get(k) for k in ("courseId", "set", "part", "parts")}
result = {"changed": sorted(man["pending"]), "removed": sorted(man["gone"]), "docs": sum(len(v) for v in library.values()),
          "notext": sorted(set(notext)), "failed": sorted(set(failed)), "meta": meta}
if stage:
    os.makedirs(stage, exist_ok=True)
    result["paths"] = {}
    for sid in list(result["changed"]):
        copy = os.path.join(stage, sid + ".json")
        try:
            shutil.copyfile(os.path.join(SHARDS, sid + ".json"), copy)
        except OSError:
            # forgotten, so that --done does not count it as written and the next run builds it again
            result["changed"].remove(sid)
            result["meta"].pop(sid, None)
            result["failed"].append(sid)
            man["shards"].pop(sid, None)
            man["pending"].remove(sid)
            save()
            continue
        result["paths"][sid] = copy
print(json.dumps(result, ensure_ascii=False))
