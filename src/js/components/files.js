// Course files from Moodle (collection "files"): read once when first needed, then shared by
// the course's materials tab, the "lecture of now" card, search and "ask Moodle".
(function () {
  const U = SH.utils;
  const st = SH.store;
  const TYPE = { lecture: "הרצאה", tutorial: "תרגול", other: "אחר" };
  const view = (SH.view.mats = SH.view.mats || { filter: "all" });

  const F = (SH.files = { state: "idle", list: [] });
  let map = new Map();
  let pending = null;
  let busy = false;
  let readAt = 0;
  let seenRun = null;
  const TTL = 10 * 60000;

  // read again after a bot run (system/status.lastRun) or after 10 minutes, on next use
  function stale() {
    const run = SH.state.system?.lastRun;
    // the status can arrive after the first read: that is not a new run
    if (run && !seenRun) seenRun = run;
    return !busy && (Date.now() - readAt > TTL || (!!run && String(run) !== String(seenRun)));
  }

  F.load = function () {
    if (pending && !stale()) return pending;
    // before the database answers there is nothing to read; the next draw asks again
    if (st.mode !== "live") return Promise.resolve(F.list);
    busy = true;
    seenRun = SH.state.system?.lastRun || null;
    // a re-read keeps showing the old list meanwhile
    if (F.state !== "ok") F.state = "loading";
    const done = () => {
      busy = false;
      readAt = Date.now();
      SH.render();
      return F.list;
    };
    pending = st.all("files").then(
      (list) => {
        F.list = list.sort((a, b) => (+b.modified || 0) - (+a.modified || 0));
        map = new Map(F.list.map((f) => [f.id, f]));
        F.state = "ok";
        return done();
      },
      () => {
        if (F.state !== "ok") F.state = "error"; // no loop: next try on "try again" or after the TTL
        return done();
      }
    );
    return pending;
  };

  // ---------- which file is the latest lesson ----------
  // Moodle's "modified" moves when an old file is edited, so the course's own order comes first:
  // the section's number or date, then the lecture number or date in the file's name.
  const WORD = "(?:הרצאה|שיעור|תרגול|מצגת|פרק|שבוע|יחידה|lecture|tutorial|class|week|unit|chapter|recitation)";
  const BY_WORD = new RegExp(WORD + "[\\s_.#-]*(\\d{1,2}(?:\\.\\d{1,2})*)(?![\\d])", "i");
  const BY_L = /(?:^|[^a-z])l(?:ec)?[\s_.-]*(\d{1,2}(?:\.\d{1,2})*)(?!\d)/i;
  const DATE = /(?:^|[^\d.])(\d{1,2})\.(\d{1,2})(?:\.(20\d\d|\d\d))?(?!\d|\.\d)/;

  function parse(text, modified) {
    let s = String(text || "").replace(/\.(pptx?|pdf|docx?)$/i, "");
    let num = null;
    let m = BY_L.exec(s);
    if (!m) {
      m = BY_WORD.exec(s);
      // "תרגול 12.11" is a date, "הרצאה 2.3" is a number
      const d = m && /^(\d+)\.(\d+)$/.exec(m[1]);
      if (d && +d[2] >= 1 && +d[2] <= 12 && +d[1] <= 31 && (+d[1] > 12 || d[2].length === 2)) m = null;
    }
    if (m) {
      const [a, b = 0, c = 0] = m[1].split(".").map(Number);
      num = a * 10000 + b * 100 + c;
      s = s.replace(m[0], " ");
    }
    let date = null;
    const d = DATE.exec(s);
    if (d && +d[1] >= 1 && +d[1] <= 31 && +d[2] >= 1 && +d[2] <= 12) {
      const ref = new Date(+modified || Date.now());
      let y = d[3] ? (+d[3] < 100 ? 2000 + +d[3] : +d[3]) : ref.getFullYear();
      // without a year: a date well after the file was saved belongs to last year
      if (!d[3] && new Date(y, d[2] - 1, +d[1]) - ref > 60 * 864e5) y--;
      date = +new Date(y, d[2] - 1, +d[1]);
    }
    return { num, date };
  }

  // one course's files, latest lesson first. A sign counts only when at least half of the
  // files carry it, so one stray date in a name does not outrank everything else
  F.latest = function (list) {
    const rows = list.map((f) => {
      const sec = parse(f.section, f.modified);
      const name = parse(f.fileName, f.modified);
      const title = parse(f.title, f.modified);
      return { f, k: [sec.num, sec.date, name.num ?? title.num, name.date ?? title.date] };
    });
    const use = [0, 1, 2, 3].filter((i) => rows.filter((r) => r.k[i] != null).length * 2 >= rows.length);
    return rows
      .sort((a, b) => {
        for (const i of use) {
          const d = (b.k[i] ?? -1) - (a.k[i] ?? -1);
          if (d) return d;
        }
        return (+b.f.modified || 0) - (+a.f.modified || 0);
      })
      .map((r) => r.f);
  };

  // ---------- the student's own tutorial group ----------
  // system/config.groups: {courseId: ["קובי", "Kobi", ...]} names the student's instructor
  const low = (s) => String(s || "").toLowerCase().replace(/[_]+/g, " ").replace(/\s+/g, " ").trim();
  const whole = (text, name) => {
    const t = low(text);
    for (let i = t.indexOf(name); i >= 0; i = t.indexOf(name, i + 1)) {
      const after = t[i + name.length] || "";
      const before = t.slice(0, i);
      // Hebrew attaches letters in front of a name ("של קובי", "לקובי"), never after
      if (!/[a-zא-ת]/.test(after) && /(^|[^a-zא-ת])[ולש]{0,2}$/.test(before)) return true;
    }
    return false;
  };
  const textsOf = (f) => [f.section, f.title, f.fileName];

  // splits one course's tutorial files into the student's own and the rest, leaving out
  // the ones that belong to another instructor
  function split(courseId, list) {
    const names = ((SH.state.config?.groups || {})[courseId] || []).map(low).filter((n) => n.length > 1);
    const isOwn = (f) => textsOf(f).some((t) => names.some((n) => whole(t, n)));
    const own = names.length ? list.filter(isOwn) : [];
    if (!own.length) return { own, rest: list };
    // other instructors: the course's staff, and folders named like the student's own
    // ("תרגול - קובי" next to "תרגול - דנה")
    const staff = (st.course(courseId)?.lecturers || [])
      .map((l) => low(l.name).replace(/^(ד"ר|ד״ר|פרופ'?|פרופ׳|מר|גב'?|dr\.?|prof\.?)\s+/, ""))
      .filter((n) => n && !names.some((x) => n.includes(x)))
      .flatMap((n) => [n, n.split(" ")[0]])
      .filter((n) => n.length > 1);
    const shapes = [];
    own.forEach((f) => {
      const s = low(f.section);
      names.forEach((n) => {
        const i = s.indexOf(n);
        if (i >= 0 && (i > 0 || s.length > n.length)) shapes.push([s.slice(0, i), s.slice(i + n.length)]);
      });
    });
    const theirs = (f) => {
      if (textsOf(f).some((t) => staff.some((n) => whole(t, n)))) return true;
      const s = low(f.section);
      return shapes.some(([a, b]) => {
        if (s.length <= a.length + b.length || !s.startsWith(a) || !s.endsWith(b)) return false;
        const mid = s.slice(a.length, s.length - b.length);
        return /^[a-zא-ת'׳.]+( [a-zא-ת'׳.]+)?$/.test(mid);
      });
    };
    return { own, rest: list.filter((f) => !isOwn(f) && !theirs(f)) };
  }

  // one course's tutorial files, latest first, the student's own group before shared files
  F.tutorials = function (courseId, list) {
    const { own, rest } = split(courseId, list);
    return F.latest(own).concat(F.latest(rest));
  };
  // across courses: drop other instructors' files, keep the given order
  F.mine = function (list) {
    const keep = new Set();
    new Set(list.map((f) => f.courseId)).forEach((id) => {
      const { own, rest } = split(id, list.filter((f) => f.courseId === id));
      own.concat(rest).forEach((f) => keep.add(f));
    });
    return list.filter((f) => keep.has(f));
  };

  SH.actions.filesRetry = () => {
    pending = null;
    F.state = "idle";
    F.load();
    SH.render();
  };
  const waiting = () => st.mode === "loading" || F.state === "loading";

  F.byId = (id) => map.get(id);
  F.of = (courseId) => F.list.filter((f) => f.courseId === courseId);
  F.has = (f) => !!f.assetId;
  F.url = (f) => {
    const u = f.assetUrl;
    if (typeof u === "string" && (u.startsWith("/_blob/") || u.startsWith(location.origin + "/_blob/"))) return u;
    return "/_blob/" + encodeURIComponent(f.assetId);
  };
  F.moodle = (f) => (/^https:\/\//.test(f.moodleUrl || "") ? f.moodleUrl : "");
  F.label = (f) => (f.kind === "slides" ? "פתח מצגת" : "פתח קובץ");

  // a source of an "ask Moodle" answer that is one of these files
  F.match = function (s) {
    if (!s || /^(announcement|info|data|summary|grades)$/.test(s.kind || "")) return null;
    const mine = F.of(s.courseId);
    const title = String(s.title || "");
    const named = mine.find((f) => f.fileName && (title === f.fileName || title.endsWith("· " + f.fileName) || title.startsWith(f.fileName + " (")));
    if (named) return named;
    const there = s.url ? mine.filter((f) => f.moodleUrl === s.url) : [];
    if (there.length === 1) return there[0];
    return mine.find((f) => f.title === title) || null;
  };

  F.openButton = function (f, cls = "sm") {
    if (F.has(f)) return `<button class="btn ${cls}" data-act="openFile" data-id="${U.esc(f.id)}">${F.label(f)}</button>`;
    const url = F.moodle(f);
    return url ? `<a class="btn ${cls}" href="${U.esc(url)}" target="_blank" rel="noopener">פתח במודל ${U.I.ext}</a>` : "";
  };

  const size = (n) => (+n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : +n > 0 ? `${Math.max(1, Math.round(n / 1024))} KB` : "");
  const date = (ms) => (+ms > 0 ? U.short(U.iso(new Date(+ms))) : "");

  F.row = function (f, withCourse) {
    const c = withCourse ? st.course(f.courseId) : null;
    const meta = [c ? c.short || c.name : "", TYPE[f.lessonType] || "", date(f.modified), size(f.sizeBytes)].filter(Boolean).map(U.esc).join(" · ");
    return `<li class="fl-row">
      <span class="fl-main"><b>${U.esc(f.title || f.fileName)}</b><span class="muted small">${meta}</span></span>
      <span class="fl-act">${F.openButton(f)}</span>
    </li>`;
  };

  // ---------- the course's "materials" tab ----------
  SH.ui.materials = function (c) {
    F.load();
    const all = F.of(c.id);
    const shown = view.filter === "all" ? all : all.filter((f) => f.lessonType === view.filter);
    const chip = (k, label) => `<button class="mk-chip fl-chip" data-act="matFilter" data-v="${k}" aria-pressed="${view.filter === k}">${label}</button>`;
    let body;
    if (waiting()) body = '<div class="empty" role="status">טוען את החומרים…</div>';
    else if (F.state === "error") body = '<div class="empty"><b>לא הצלחתי לטעון את רשימת הקבצים</b><button class="btn sm" data-act="filesRetry">נסה שוב</button></div>';
    else if (!all.length) body = '<div class="empty"><b>עוד אין כאן חומרים</b>מצגות וקבצים שיעלו למודל יופיעו כאן אחרי הריצה הבאה של הבוט.</div>';
    else if (!shown.length) body = '<div class="empty"><b>אין קבצים מהסוג הזה</b>אפשר לבחור "הכל" ולראות את כל החומרים.</div>';
    else {
      // the list is newest first, so sections come out ordered by their newest file
      const groups = new Map();
      shown.forEach((f) => {
        const k = f.section || "ללא יחידה";
        if (!groups.has(k)) groups.set(k, []);
        groups.get(k).push(f);
      });
      body = [...groups].map(([name, list]) => `<h3 class="fl-sec">${U.esc(name)}</h3><ul class="fl">${list.map((f) => F.row(f)).join("")}</ul>`).join("");
    }
    return `<section class="card">
      <div class="card-h"><h2>חומרים</h2><span class="muted small">מצגות וקבצים מהמודל</span></div>
      <div class="card-b">
        ${all.length ? `<div class="mk-chips" role="group" aria-label="סינון לפי סוג מפגש">${chip("all", "הכל")}${chip("lecture", "הרצאות")}${chip("tutorial", "תרגולים")}</div>` : ""}
        ${body}
      </div>
    </section>`;
  };
  SH.actions.matFilter = (el) => {
    view.filter = el.dataset.v;
    SH.render();
  };

  // ---------- home: the lecture of now ----------
  SH.ui.nowLecture = function () {
    const l = SH.currentLesson();
    if (!l) return "";
    F.load();
    const c = l.course;
    const want = l.tutorial ? "tutorial" : "lecture";
    const mine = F.of(c.id);
    const newest = (type) => {
      const list = mine.filter((f) => f.lessonType === type);
      return (type === "tutorial" ? F.tutorials(c.id, list) : F.latest(list))[0];
    };
    const file = newest(want) || newest("lecture");
    const days = U.dayDiff(l.date);
    const day = days === 0 ? "היום" : days === 1 ? "מחר" : U.long(l.date);
    const time = `${day} ${l.start}${l.end ? "–" + l.end : ""}`;
    let main = "";
    let note = "";
    if (file) {
      main = F.openButton(file, "primary");
      note = `${file.lessonType !== want ? "אין עדיין קובץ תרגול. ההרצאה האחרונה: " : ""}${U.esc(file.title || file.fileName)}`;
    } else if (waiting()) note = "טוען את החומרים…";
    else if (F.state === "error") note = "לא הצלחתי לטעון את רשימת הקבצים.";
    else note = "עוד אין באתר קובץ לשיעור הזה.";
    return `<section class="card now-card" aria-labelledby="now-h" style="--cc:${U.esc(c.color || "")}">
      <div class="card-h"><h2 id="now-h">ההרצאה של עכשיו</h2><span class="td-tag ${l.live ? "live" : ""}">${l.live ? "עכשיו" : "הבא"}</span></div>
      <div class="card-b now-b">
        <div class="now-what">
          <b class="now-course">${U.esc(c.name)}</b>
          <span class="muted">${[time, l.type, l.room].filter(Boolean).map(U.esc).join(" · ")}</span>
          <span class="small now-file">${note}</span>
        </div>
        <div class="now-act">
          ${main}
          <button class="now-more" data-act="go" data-page="course" data-id="${U.esc(c.id)}" data-tab="files">כל החומרים של הקורס</button>
        </div>
      </div>
    </section>`;
  };
})();
