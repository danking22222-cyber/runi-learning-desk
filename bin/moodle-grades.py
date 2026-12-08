#!/usr/bin/python3 -I
# Read-only. The grade of every graded item (quiz, assignment, exam, course total) in the given courses.
#   moodle-grades.py [--state PATH] <userid> <moodleCourseId> [<moodleCourseId> ...]
# Prints one JSON line:
#   {"changed": [{"courseId": "m<id>", "items": [...]}], "new": ["ציון חדש: <name> <grade>", ...], "errors": [...]}
# An item is {name, type: quiz|assign|exam|other|total, grade, max?, percent?, date?, feedback?}.
# "max" and "percent" are left out of scale grades (Pass/Fail), where a number would be meaningless.
# A course keeps being listed until `moodle-grades.py [--state PATH] --done <courseId> ...` is run
# (after the site was updated). A course whose call failed is only listed in "errors".
import sys, os, re, json, html, time, shutil, subprocess

for _s in (sys.stdout, sys.stderr):   # Hebrew output on Windows, whose console default is not UTF-8 (-I ignores PYTHONIOENCODING)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

D = os.path.expanduser("~/.runi-desk")
WIN = os.name == "nt"
USAGE = "usage: moodle-grades.py [--state PATH] <userid> <courseid>... | [--state PATH] --done <courseId>..."
QUIZ = re.compile(r"(?i)בוחן|בחנים|מבדק|\bquiz")
EXAM = re.compile(r"(?i)מבחן|בחינה|בחינת|מועד [אבג]\b|\bexam\b|\bmidterm\b|\bfinal exam\b")

def stop(error):
    print(json.dumps({"error": error}))
    sys.exit(1)

def sh(name):
    """command line for one of the bash helpers (Windows cannot run a .sh file directly)"""
    path = os.path.join(D, name)
    return [shutil.which("bash") or "bash", path] if WIN else [path]

def ws(fn, *args):
    try:
        p = subprocess.run(sh("moodle.sh") + [fn, *args], capture_output=True, timeout=120)
        r = json.loads(p.stdout.decode("utf-8"))
    except Exception:
        return None
    if isinstance(r, dict) and r.get("errorcode") in ("invalidtoken", "nokey"):
        stop(r["errorcode"])
    return r

def plain(s):
    s = re.sub(r"(?i)<(br|/p|/div|/li|/tr|/h\d)[^>]*>", " ", str(s or ""))
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s.replace("‏", "").replace("‎", "")).strip()

def number(x):
    return int(x) if float(x).is_integer() else round(float(x), 2)

def item_of(g):
    """one Moodle grade item as the site stores it, or None when it is hidden or not graded yet"""
    if g.get("gradeishidden") or g.get("gradehiddenbydate"):
        return None
    grade = plain(g.get("gradeformatted"))
    if grade in ("", "-"):
        return None
    kind, module = g.get("itemtype"), g.get("itemmodule")
    name = plain(g.get("itemname"))
    if kind == "course":
        name, typ = "ציון הקורס", "total"
    else:
        name = name or ("ציון ביניים" if kind == "category" else "ציון")
        if EXAM.search(name):
            typ = "exam"
        elif module in ("quiz", "assign"):
            typ = module
        else:
            typ = "quiz" if QUIZ.search(name) else "other"   # quizzes entered by hand
    out = {"name": name, "type": typ, "grade": grade}
    low, high, raw = g.get("grademin"), g.get("grademax"), g.get("graderaw")
    if not g.get("scaleid") and re.match(r"-?\d", grade) and high is not None:
        out["max"] = number(high)
        if raw is not None and high > (low or 0):
            out["percent"] = number((raw - (low or 0)) * 100.0 / (high - (low or 0)))
    if g.get("gradedategraded"):
        out["date"] = time.strftime("%Y-%m-%d", time.localtime(g["gradedategraded"]))
    feedback = plain(g.get("feedback"))
    if feedback:
        out["feedback"] = feedback if len(feedback) <= 200 else feedback[:199].rstrip() + "…"
    return out

def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        if not isinstance(state, dict):
            state = {}
    except Exception:
        state = {}
    state.setdefault("done", {})
    state.setdefault("pending", {})
    return state

def save(path, state):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)

def news(old, items):
    """short lines for grades that appeared or changed; the course total only when nothing else did"""
    seen = {}
    for i in old:
        seen.setdefault((i["name"], i["type"]), []).append(i["grade"])
    lines, totals = [], []
    for i in items:
        before = seen.get((i["name"], i["type"]), [])
        if i["grade"] in before:
            before.remove(i["grade"])
            continue
        line = "%s: %s %s" % ("ציון עודכן" if before else "ציון חדש", i["name"], i["grade"])
        (totals if i["type"] == "total" else lines).append(line)
    return lines or totals

def main():
    argv, path = sys.argv[1:], os.path.join(D, "grades-manifest.json")
    if "--state" in argv:
        i = argv.index("--state")
        if i + 1 >= len(argv):
            sys.exit(USAGE)
        path = os.path.abspath(argv[i + 1])
        del argv[i:i + 2]
    done = argv[:1] == ["--done"]
    if done:
        argv = argv[1:]
    if not argv or not all(re.fullmatch(r"m?\d+", a) for a in argv) or (not done and len(argv) < 2):
        sys.exit(USAGE)
    state = load(path)

    if done:
        for a in argv:
            cid = "m" + a.lstrip("m")
            if cid in state["pending"]:
                state["done"][cid] = state["pending"].pop(cid)
        save(path, state)
        print('{"ok": true}')
        return

    userid, courses = argv[0].lstrip("m"), [a.lstrip("m") for a in argv[1:]]
    changed, new, errors = [], [], []
    for course in courses:
        cid = "m" + course
        r = ws("gradereport_user_get_grade_items", "courseid=" + course, "userid=" + userid)
        try:
            report = r["usergrades"][0]["gradeitems"]
            items = [x for x in (item_of(g) for g in report) if x]
        except Exception:
            code = r.get("errorcode") if isinstance(r, dict) else None
            errors.append("%s: %s" % (cid, code or "moodle-unavailable"))
            continue
        old = state["done"].get(cid, [])
        if items == old:
            state["pending"].pop(cid, None)
            continue
        state["pending"][cid] = items
        changed.append({"courseId": cid, "items": items})
        new += news(old, items)
    save(path, state)
    print(json.dumps({"changed": changed, "new": new, "errors": errors}, ensure_ascii=False))

main()
