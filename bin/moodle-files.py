#!/usr/bin/python3 -I
# Read-only towards Moodle. Prepares the course files (PDF, PowerPoint, Word) so they can be opened from the site:
# keeps the originals in Documents/MyMoodle/<course>/, makes a PDF of every office file, and tells the bot what to upload.
#   moodle-files.py --stage DIR [--max-new N] [--time SEC] <moodleCourseId> ...   one JSON line:
#       {"upload": [{"id","path","meta"}], "metaOnly": [{"id","meta"}], "update": [{"id","meta"}], "removed": [ids],
#        "remaining": n, "errors": [...]}
#   "update" is a published file whose title or section changed on Moodle. --time is how long the run may take (600).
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
RUN_TIME = 600             # seconds the run may take (--time); the bot gives it 10 minutes
START_FOR = HARD_STOP = 0  # set from RUN_TIME: new files are started until START_FOR, nothing goes on past HARD_STOP
CONVERT_TIMEOUT = 150
MAXFAILS = 3               # after this many failed conversions the file is listed without a PDF
MAXOFFERS = 3              # offered this often without --done: listed without a PDF, behind the new files
RETRY_AFTER = 7 * 86400    # a failed conversion or upload is tried again after this long
SITE_FIELDS = ("title", "section", "lessonType", "moodleUrl")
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

class Stuck(Exception):
    """timed out and no Office process of ours to stop (for slides: probably the student's own PowerPoint is busy)"""

def office_installed(ext):
    if not WIN:
        return False
    try:
        import winreg
        app = "PowerPoint" if ext in ("ppt", "pptx") else "Word"
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, app + ".Application"))
        return True
    except OSError:
        return False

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
        if not os.path.exists(pidfile):
            raise Stuck()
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
opt = {"--stage": None, "--state": None, "--docs": None, "--max-new": None, "--time": None}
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
            man["files"][fid].update(pending=False, dirty=False, offers=0)
            drop_cache(fid)
    save()
    print('{"ok": true}')
    sys.exit(0)

courses = list(dict.fromkeys(c for c in rest if c.isdigit()))
if not courses or not (dry or opt["--stage"]):
    sys.exit("usage: moodle-files.py --stage DIR [--max-new N] [--time SEC] <moodleCourseId> ... | --done <id> ... | --dry-run <moodleCourseId> ...")
max_new = int(opt["--max-new"]) if opt["--max-new"] else 10 ** 9
RUN_TIME = int(opt["--time"] or RUN_TIME)
START_FOR, HARD_STOP = RUN_TIME * 0.6, RUN_TIME * 560 / 600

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

# removals: never on one odd answer from Moodle
for cid in sorted(listed):
    held = [x for x, e in man["files"].items() if e["meta"]["courseId"] == cid]
    present = sum(x["meta"]["courseId"] == cid for x in items.values())
    missing = [x for x in held if x not in items]
    if held and (not present or len(missing) * 2 > len(held)):
        errors.append("course %s: %d of %d files missing, nothing removed" % (cid[1:], len(missing), len(held)))
        continue
    for fid in missing:
        if "missingSince" not in man["files"][fid]:
            man["files"][fid]["missingSince"] = int(time.time())
        else:                                     # missing on a second run in a row
            man["removed"][fid] = man["files"].pop(fid)["meta"]["courseId"]
            if not dry:
                drop_cache(fid)
for fid, item in items.items():
    man["removed"].pop(fid, None)
    e = man["files"].get(fid)
    if not e:
        continue
    e.pop("missingSince", None)
    changed = {k: item["meta"][k] for k in SITE_FIELDS if e["meta"].get(k) != item["meta"][k]}
    if changed:                                   # renamed or moved on Moodle: the site's document follows
        e["meta"].update(changed)
        if not e.get("pending"):
            e["dirty"] = True

def used_bytes(but):
    return sum(e.get("bytes", 0) for x, e in man["files"].items() if x != but)

def reason_gone(item, e):
    """a file listed without a PDF gets another try when what stopped it may be over"""
    why = e.get("reason")
    if why == "budget":
        return used_bytes(item["id"]) + e.get("need", 0) <= BUDGET
    if why == "office":
        return office_installed(item["ext"])
    if why in ("convert", "upload"):
        return time.time() - e.get("at", 0) > RETRY_AFTER
    return False                                  # "large" and "protected" stay until the file changes

def status(item):
    e = man["files"].get(item["id"])
    if not e:
        return "new"
    if e["stamp"] != item["stamp"]:
        return "changed"
    if e.get("pending"):
        return "pending" if e.get("mode") == "meta" or os.path.exists(cached(item["id"])) else "changed"
    if e.get("mode") == "meta" and reason_gone(item, e):
        return "retry"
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
slides_stuck = False

def offer(fid):
    e = man["files"][fid]
    e["offers"] = e.get("offers", 0) + 1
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

def left():
    return HARD_STOP - (time.time() - T0)

def process(item, retry):
    global slides_stuck, remaining
    fid, ext, meta = item["id"], item["ext"], dict(item["meta"])
    old = man["files"].get(fid)
    label = meta["fileName"][:60]
    tmp = tempfile.mkdtemp(prefix="runi-")
    try:
        source = os.path.join(tmp, "f." + ext)       # plain ASCII name for curl and Office
        limit = max(5, min(300, left()))
        # no pipes: after a timeout a curl that is still running must not keep this script waiting
        p = subprocess.run(sh("moodle-file.sh") + [item["url"], source], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=limit)
        if p.returncode or not os.path.isfile(source) or not looks_right(source, ext):
            errors.append("download failed: " + label)
            return
        digest = sha256(source)
        if old and not retry and old["hash"] == digest and not (old.get("pending") and old["mode"] == "upload" and not os.path.exists(cached(fid))):
            old["stamp"] = item["stamp"]              # touched on Moodle, same content: nothing to upload
            return
        local = keep_original(item, source, digest, old)
        pdf, why = (source, None) if ext == "pdf" else (None, "protected")
        if pdf is None and not (ext in ("pptx", "docx") and not is_zip(source)):   # password-protected: listed only
            try:
                pdf = make_pdf(source, tmp)
                man["fails"].pop(fid, None)
            except NoOffice:
                errors.append("Office is not available: " + label)
                why = "office"
            except Exception as problem:
                if left() < 10:
                    errors.append("out of time: " + label)
                    return
                if isinstance(problem, Stuck) and meta["kind"] == "slides":
                    slides_stuck = True
                    errors.append("PowerPoint did not answer, slides are left for the next run")
                last = man["fails"].get(fid) or ["", 0]
                n = last[1] + 1 if last[0] == item["stamp"] else 1
                man["fails"][fid] = [item["stamp"], n]
                errors.append("conversion failed (%d): %s" % (n, label))
                if n < MAXFAILS:
                    return
                why = "convert"
        size = os.path.getsize(pdf) if pdf else 0
        fits = bool(pdf) and size <= MAXPDF and used_bytes(fid) + size <= BUDGET
        if pdf and not fits:
            why = "large" if size > MAXPDF else "budget"
        meta["sizeBytes"] = size if fits else os.path.getsize(source)
        meta["hash"] = digest
        drop_cache(fid)
        if fits:
            shutil.copyfile(pdf, cached(fid))
        entry = {"key": item["key"], "stamp": item["stamp"], "hash": digest, "local": local, "meta": meta,
                 "mode": "upload" if fits else "meta", "bytes": size if fits else 0, "pending": True, "offers": 0}
        if not fits:
            entry.update(reason=why, need=size, at=int(time.time()))
        man["files"][fid] = entry
        if retry and not fits and old["meta"] == meta:
            entry.update(pending=False, dirty=old.get("dirty", False))    # the site already says this
            return
        offer(fid)
    except subprocess.TimeoutExpired:
        if left() < 10:
            remaining += 1
        else:
            errors.append("download timed out: " + label)
    except OSError as e:
        errors.append("%s: %s" % (type(e).__name__, label))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        save()

def room():
    return len(upload) + len(meta_only) < max_new

fresh, retries, stale = [], [], []
for item in sorted(items.values(), key=order):
    state = status(item)
    if state == "pending":                        # offered before and not confirmed yet
        e = man["files"][item["id"]]
        if e.get("offers", 0) >= MAXOFFERS:
            if e["mode"] == "upload":
                e.update(mode="meta", reason="upload", at=int(time.time()), need=e["bytes"], bytes=0)
                e["meta"]["sizeBytes"] = item["size"]
                drop_cache(item["id"])
                errors.append("upload keeps failing, listed without a PDF: " + e["meta"]["fileName"][:60])
            stale.append(item)
        elif room():
            offer(item["id"])
        else:
            remaining += 1
    elif state == "retry":
        retries.append(item)
    elif state != "unchanged":
        fresh.append(item)

for item, retry in [(x, False) for x in fresh] + [(x, True) for x in retries]:
    if (slides_stuck and item["meta"]["kind"] == "slides") or not room() or time.time() - T0 > START_FOR:
        remaining += 1
        continue
    process(item, retry)

for item in stale:                                # only into slots the new files left free
    if room():
        offer(item["id"])
    else:
        remaining += 1

update = [{"id": x, "meta": man["files"][x]["meta"]} for x in sorted(items)
          if x in man["files"] and man["files"][x].get("dirty") and not man["files"][x].get("pending")]

save()
print(json.dumps({"upload": upload, "metaOnly": meta_only, "update": update[:max_new], "removed": sorted(man["removed"]),
                  "remaining": remaining + max(0, len(update) - max_new), "errors": errors[:20]}, ensure_ascii=False))
