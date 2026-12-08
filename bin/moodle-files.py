#!/usr/bin/python3 -I
# Read-only towards Moodle. Prepares the course files (PDF, PowerPoint, Word) so they can be opened from the site:
# keeps the originals in Documents/MyMoodle/<course>/, makes a PDF of every office file, and tells the bot what to upload.
#   moodle-files.py --stage DIR [--max-new N] <moodleCourseId> ...   one JSON line:
#       {"upload": [{"id","path","meta"}], "metaOnly": [{"id","meta"}], "removed": [ids], "remaining": n, "errors": [...]}
#   moodle-files.py --done <id> ...        those ids are on the site now (until then they are offered again)
#   moodle-files.py --dry-run <moodleCourseId> ...   counts only, nothing is downloaded or saved
#   --state DIR and --docs DIR move the manifest and the originals elsewhere (for tests).
import sys, os, re, json, time, shutil, hashlib, tempfile, subprocess, unicodedata

for _s in (sys.stdout, sys.stderr):   # Hebrew output on Windows (-I ignores PYTHONIOENCODING)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

D = os.path.expanduser("~/.runi-desk")
HERE = os.path.dirname(os.path.abspath(__file__))
WIN = os.name == "nt"
EXTS = {"pdf": "pdf", "ppt": "slides", "pptx": "slides", "doc": "doc", "docx": "doc"}
MiB = 1024 * 1024
MAXPDF = 20 * MiB          # larger files are listed on the site but not uploaded
BUDGET = 880 * MiB         # all uploaded files together
START_FOR = 360            # seconds in which new files are still started (the bot gives the run 10 minutes)
HARD_STOP = 560
CONVERT_TIMEOUT = 150
MAXFAILS = 3               # after this many failed conversions the file is listed without a PDF
T0 = time.time()

def sh(name):
    """command line for one of the bash helpers (Windows cannot run a .sh file directly)"""
    path = os.path.join(D, name)
    return [shutil.which("bash") or "bash", path] if WIN else [path]

def stop(error):
    print(json.dumps({"error": error}))
    sys.exit(1)

def ws(fn, *args):
    try:
        p = subprocess.run(sh("moodle.sh") + [fn, *args], capture_output=True, timeout=120)
        r = json.loads(p.stdout.decode("utf-8"))
    except Exception:
        stop("moodle-unavailable")
    if isinstance(r, dict) and r.get("errorcode") in ("invalidtoken", "nokey"):
        stop(r["errorcode"])
    return r

# ---------- lecture or tutorial ----------
TUT = re.compile(r"תרגול|תרגיל|מתרגל|(?i:recitation|tutorial)|_R[_.]")
LEC = re.compile(r"הרצא|שיעור(?!י בית)|(?i:lecture)|_L[_.]")
SLIDEWORD = re.compile(r"מצג")
READING = re.compile(r"חומר(?:י)? (?:קריאה|עזר)|מאמרים")

def lesson_type(filename, title, module, section):
    ext = filename.lower().rsplit(".", 1)[-1]
    own, around = filename + "\n" + title, module + "\n" + section
    if TUT.search(own):
        return "tutorial"
    if ext not in ("ppt", "pptx") and (READING.search(module) or "תמלול" in filename):
        return "other"          # articles, study tips and transcripts, even when they mention a lecture
    if LEC.search(own):
        return "lecture"
    if TUT.search(around):
        return "tutorial"
    if LEC.search(around) or SLIDEWORD.search(own + around) or ext in ("ppt", "pptx"):
        return "lecture"
    return "other"

def order(item):
    kind, lesson = item["meta"]["kind"], item["meta"]["lessonType"]
    group = 2 if kind == "doc" else (0 if lesson != "other" else 1)
    return (group, -item["meta"]["modified"])

# ---------- names ----------
def safe(name, limit):
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C")
    name = re.sub(r'[<>:"/\\|?*]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    stem, ext = os.path.splitext(name)
    if len(ext) > 6:
        stem, ext = name, ""
    stem = stem[:limit].rstrip(" .") or "file"
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", stem):
        stem = "_" + stem
    return stem + ext

def url_key(url):
    """the number after /content/ in a Moodle file address grows on every edit of the folder; it is the same file"""
    return re.sub(r"/(mod_resource|mod_folder)/content/\d+/", r"/\1/content/0/", url)

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(MiB), b""):
            h.update(block)
    return h.hexdigest()

def is_zip(path):
    with open(path, "rb") as f:
        return f.read(2) == b"PK"

def looks_right(path, ext):
    with open(path, "rb") as f:
        head = f.read(1024)
    if ext == "pdf":
        return b"%PDF" in head
    # office files: a zip, or the older container (old formats, and password-protected new ones)
    return head[:4] in (b"\xd0\xcf\x11\xe0", b"{\\rt") or head[:2] == b"PK"

# ---------- Office to PDF ----------
class NoOffice(Exception):
    pass

def powershell(*args, **kw):
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", *args],
                          stdin=subprocess.DEVNULL, capture_output=True, **kw)

def kill_office(pidfile):
    """stops only the Office process that to-pdf.ps1 started, and only while it has no window"""
    try:
        name, pid = open(pidfile, encoding="ascii").read().split()
        if name in ("POWERPNT", "WINWORD") and pid.isdigit():
            powershell("-Command", "Get-Process -Id %s -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -eq '%s' "
                       "-and $_.MainWindowHandle -eq 0 } | Stop-Process -Force" % (pid, name), timeout=60)
    except Exception:
        pass

def convert(src, dst, intent, timeout):
    if not WIN:
        raise NoOffice()
    pidfile = dst + ".pid"
    if os.path.exists(pidfile):
        os.remove(pidfile)
    try:
        p = powershell("-ExecutionPolicy", "RemoteSigned", "-File", os.path.join(HERE, "to-pdf.ps1"),
                       "-Src", src, "-Dst", dst, "-Intent", intent, "-PidFile", pidfile, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_office(pidfile)
        raise
    if p.returncode == 3:
        raise NoOffice()
    if p.returncode or not os.path.exists(dst):
        kill_office(pidfile)
        raise RuntimeError("conversion failed")

def make_pdf(src, tmp):
    """the PDF of an office file; slides that come out too large are exported again at screen quality"""
    out = os.path.join(tmp, "print.pdf")
    convert(src, out, "print", max(30, min(CONVERT_TIMEOUT, HARD_STOP - (time.time() - T0))))
    if os.path.getsize(out) > MAXPDF:
        small = os.path.join(tmp, "screen.pdf")
        try:
            convert(src, small, "screen", max(30, min(CONVERT_TIMEOUT, HARD_STOP - (time.time() - T0))))
            if os.path.getsize(small) < os.path.getsize(out):
                out = small
        except Exception:
            pass
    return out

# ---------- arguments and manifest ----------
args = sys.argv[1:]
opt = {"--stage": None, "--state": None, "--docs": None, "--max-new": None}
done_mode = dry = False
rest = []
i = 0
while i < len(args):
    a = args[i]
    if a in opt:
        if i + 1 >= len(args):
            sys.exit("missing value for " + a)
        opt[a] = args[i + 1]
        i += 2
        continue
    if a == "--done":
        done_mode = True
    elif a == "--dry-run":
        dry = True
    else:
        rest.append(a)
    i += 1

STATE = os.path.abspath(opt["--state"] or os.path.join(D, "files"))
DOCS = os.path.abspath(opt["--docs"] or os.path.join(os.environ.get("USERPROFILE") or os.path.expanduser("~"), "Documents", "MyMoodle"))
CACHE = os.path.join(STATE, "pdf")
MAN = os.path.join(STATE, "manifest.json")

try:
    with open(MAN, encoding="utf-8") as f:
        man = json.load(f)
except FileNotFoundError:
    man = {}
except Exception:
    stop("manifest-unreadable")
for k in ("files", "removed", "fails"):
    man.setdefault(k, {})

def save():
    os.makedirs(CACHE, mode=0o700, exist_ok=True)
    with open(MAN + ".tmp", "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False)
    os.replace(MAN + ".tmp", MAN)

def cached(fid):
    return os.path.join(CACHE, fid + ".pdf")

def drop_cache(fid):
    if os.path.exists(cached(fid)):
        os.remove(cached(fid))

if done_mode:
    for fid in rest:
        man["removed"].pop(fid, None)
        if fid in man["files"]:
            man["files"][fid]["pending"] = False
            drop_cache(fid)
    save()
    print('{"ok": true}')
    sys.exit(0)

courses = list(dict.fromkeys(c for c in rest if c.isdigit()))
if not courses or not (dry or opt["--stage"]):
    sys.exit("usage: moodle-files.py --stage DIR [--max-new N] <moodleCourseId> ... | --done <id> ... | --dry-run <moodleCourseId> ...")
max_new = int(opt["--max-new"]) if opt["--max-new"] else 10 ** 9

# ---------- what is on Moodle ----------
try:
    BASE = open(os.path.join(D, "moodle-base"), encoding="utf-8").read().strip()
except OSError:
    BASE = "https://moodle.runi.ac.il/2027"
r = ws("core_course_get_courses_by_field", "field=ids", "value=" + ",".join(courses))
names = {str(c["id"]): re.sub(r"(?<=[א-ת])(?=[A-Z])", " ", re.sub(r"<[^>]+>", " ", c.get("fullname", "")))
         for c in (r.get("courses", []) if isinstance(r, dict) else [])}   # "עבריתEnglish" gets its space back

known = {e["key"]: fid for fid, e in man["files"].items()}
items, listed, errors = {}, set(), []
for c in courses:
    sections = ws("core_course_get_contents", "courseid=" + c)
    if not isinstance(sections, list):
        errors.append("course %s not readable" % c)
        continue
    listed.add("m" + c)
    for s in sections:
        for m in s.get("modules", []):
            for f in m.get("contents", []) or []:
                name, furl = f.get("filename", ""), str(f.get("fileurl", ""))
                ext = name.lower().rsplit(".", 1)[-1]
                if f.get("type") != "file" or ext not in EXTS or not furl.startswith(BASE + "/"):
                    continue
                url = furl.split("?")[0]
                key = url_key(url)
                fid = known.get(key) or "f" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
                mname, section = (m.get("name") or "").strip(), (s.get("name") or "").strip()
                title = name if m.get("modname") == "folder" else (mname or name)
                view = str(m.get("url") or "")
                if not view.startswith("https://"):
                    view = "%s/course/view.php?id=%s" % (BASE, c)
                items[fid] = {"id": fid, "key": key, "url": furl, "course": c, "ext": ext,
                              "stamp": "%s/%s" % (f.get("timemodified"), f.get("filesize")), "size": f.get("filesize") or 0,
                              "meta": {"courseId": "m" + c, "fileName": name, "title": title, "section": section,
                                       "lessonType": lesson_type(name, title, mname, section), "kind": EXTS[ext],
                                       "moodleUrl": view, "modified": int(f.get("timemodified") or 0) * 1000}}

for fid in [x for x, e in man["files"].items() if e["meta"]["courseId"] in listed and x not in items]:
    man["removed"][fid] = man["files"].pop(fid)["meta"]["courseId"]
    if not dry:
        drop_cache(fid)
for fid in items:
    man["removed"].pop(fid, None)

def status(item):
    e = man["files"].get(item["id"])
    if not e:
        return "new"
    if e["stamp"] != item["stamp"]:
        return "changed"
    if e.get("pending"):
        return "pending" if e.get("mode") == "meta" or os.path.exists(cached(item["id"])) else "changed"
    return "unchanged"

if dry:
    out = {}
    for c in courses:
        mine = [x for x in items.values() if x["course"] == c]
        row = {"name": names.get(c, ""), "files": len(mine), "MiB": round(sum(x["size"] for x in mine) / MiB, 1),
               "over20MiB": sum(x["ext"] == "pdf" and x["size"] > MAXPDF for x in mine)}
        for x in mine:
            for k in (status(x), x["meta"]["lessonType"], x["meta"]["kind"]):
                row[k] = row.get(k, 0) + 1
        out[c] = row
    print(json.dumps({"dryRun": out, "removed": sorted(man["removed"]), "errors": errors}, ensure_ascii=False))
    sys.exit(0)

# ---------- the work ----------
STAGE = os.path.abspath(opt["--stage"])
os.makedirs(STAGE, exist_ok=True)
save()
upload, meta_only, remaining = [], [], 0

def offer(fid):
    e = man["files"][fid]
    if e["mode"] == "upload":
        path = os.path.join(STAGE, fid + ".pdf")
        shutil.copyfile(cached(fid), path)
        upload.append({"id": fid, "path": path, "meta": e["meta"]})
    else:
        meta_only.append({"id": fid, "meta": e["meta"]})

def keep_original(item, source, digest, old):
    """Documents/MyMoodle/<course>/<file>; a file the student has changed is never overwritten"""
    folder = os.path.join(DOCS, safe(names.get(item["course"]) or "m" + item["course"], 100))
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(safe(item["meta"]["fileName"], 100))
    previous = (old or {}).get("local")
    if previous and os.path.isfile(previous) and sha256(previous) == old["hash"]:
        target = previous
    else:
        taken = {e.get("local") for x, e in man["files"].items() if x != item["id"]}
        n, target = 1, os.path.join(folder, stem + ext)
        while target in taken or (os.path.exists(target) and sha256(target) != digest):
            n += 1
            target = os.path.join(folder, "%s (%d)%s" % (stem, n, ext))
    if not (os.path.isfile(target) and sha256(target) == digest):
        shutil.copyfile(source, target)
    return target

def process(item):
    fid, ext, meta = item["id"], item["ext"], dict(item["meta"])
    old = man["files"].get(fid)
    label = meta["fileName"][:60]
    tmp = tempfile.mkdtemp(prefix="runi-")
    try:
        source = os.path.join(tmp, "f." + ext)       # plain ASCII name for curl and Office
        p = subprocess.run(sh("moodle-file.sh") + [item["url"], source], capture_output=True, timeout=300)
        if p.returncode or not os.path.isfile(source) or not looks_right(source, ext):
            errors.append("download failed: " + label)
            return
        digest = sha256(source)
        if old and old["hash"] == digest and not (old.get("pending") and old["mode"] == "upload" and not os.path.exists(cached(fid))):
            old["stamp"] = item["stamp"]              # touched on Moodle, same content: nothing to upload
            return
        local = keep_original(item, source, digest, old)
        pdf = source if ext == "pdf" else None
        if pdf is None and not (ext in ("pptx", "docx") and not is_zip(source)):   # password-protected: listed only
            try:
                pdf = make_pdf(source, tmp)
                man["fails"].pop(fid, None)
            except NoOffice:
                errors.append("Office is not available: " + label)
            except Exception:
                if time.time() - T0 > HARD_STOP - 10:
                    errors.append("out of time: " + label)
                    return
                last = man["fails"].get(fid) or ["", 0]
                n = last[1] + 1 if last[0] == item["stamp"] else 1
                man["fails"][fid] = [item["stamp"], n]
                errors.append("conversion failed (%d): %s" % (n, label))
                if n < MAXFAILS:
                    return
        size = os.path.getsize(pdf) if pdf else 0
        used = sum(e.get("bytes", 0) for x, e in man["files"].items() if x != fid)
        fits = bool(pdf) and size <= MAXPDF and used + size <= BUDGET
        meta["sizeBytes"] = size if fits else os.path.getsize(source)
        meta["hash"] = digest
        drop_cache(fid)
        if fits:
            shutil.copyfile(pdf, cached(fid))
        man["files"][fid] = {"key": item["key"], "stamp": item["stamp"], "hash": digest, "local": local, "meta": meta,
                             "mode": "upload" if fits else "meta", "bytes": size if fits else 0, "pending": True}
        offer(fid)
    except subprocess.TimeoutExpired:
        errors.append("download timed out: " + label)
    except OSError as e:
        errors.append("%s: %s" % (type(e).__name__, label))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        save()

todo = []
for item in sorted(items.values(), key=order):
    state = status(item)
    if state == "pending":                        # offered before and not confirmed yet
        if len(upload) + len(meta_only) < max_new:
            offer(item["id"])
        else:
            remaining += 1
    elif state != "unchanged":
        todo.append(item)

for item in todo:
    if len(upload) + len(meta_only) >= max_new or time.time() - T0 > START_FOR:
        remaining += 1
        continue
    process(item)

save()
print(json.dumps({"upload": upload, "metaOnly": meta_only, "removed": sorted(man["removed"]),
                  "remaining": remaining, "errors": errors[:20]}, ensure_ascii=False))
