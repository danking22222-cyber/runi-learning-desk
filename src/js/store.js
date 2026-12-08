// Data layer: every read and write of the site goes through here.
// Live data comes from the artifact's db capability; without it the page
// shows a read-only notice and keeps working on whatever it has.
(function () {
  const U = SH.utils;

  const LISTS = [
    "courses",
    "tasks",
    "events",
    "summaries",
    "announcements",
    "flashcards",
    "enrichment",
    "weekly",
    "grades",
    "focus",
  ];

  const DOCS = {
    system: "system/status",
    config: "system/config",
    bannerPrefs: "prefs/banner",
    bellPrefs: "prefs/bell",
    boardPrefs: "prefs/board",
  };

  const S = (SH.state = {});
  LISTS.forEach((c) => (S[c] = []));
  Object.keys(DOCS).forEach((k) => (S[k] = {}));

  // a copy of the last data in this browser, so the next visit paints at once;
  // the live data replaces it as soon as it arrives
  const CACHE = "runi-desk-cache-1";
  let cached = false;
  let cacheTimer = 0;

  function readCache() {
    try {
      const c = JSON.parse(localStorage.getItem(CACHE) || "null");
      if (!c || !Array.isArray(c.courses) || !c.courses.length) return;
      LISTS.forEach((k) => Array.isArray(c[k]) && (S[k] = c[k]));
      Object.keys(DOCS).forEach((k) => c[k] && (S[k] = c[k]));
      cached = true;
    } catch {}
  }

  function writeCache() {
    clearTimeout(cacheTimer);
    cacheTimer = setTimeout(() => {
      if (loaded.size < LISTS.length) return;
      const pack = (trim) => {
        const c = {};
        LISTS.forEach((k) => (c[k] = trim && k === "summaries" ? S[k].map((s) => ({ ...s, body: "טוען את הסיכום…" })) : S[k]));
        Object.keys(DOCS).forEach((k) => (c[k] = S[k]));
        return JSON.stringify(c);
      };
      try {
        localStorage.setItem(CACHE, pack(false));
      } catch {
        try {
          localStorage.setItem(CACHE, pack(true));
        } catch {}
      }
    }, 1500);
  }

  let db = null;
  const loaded = new Set();
  const watched = new Set();
  let changed = () => {};
  const queues = {};

  function errMsg(e) {
    if (e?.code === "quota_exceeded") return "אין מקום לעוד פריטים. מחק פריטים ישנים ונסה שוב.";
    if (e?.code === "invalid_argument") return "אין הרשאה לשנות את הנתונים כאן.";
    return "השמירה לא הצליחה. נסה שוב בעוד רגע.";
  }

  // one write at a time per document
  function queued(path, fn) {
    const prev = queues[path] || Promise.resolve();
    const next = prev.then(fn).catch((e) => U.toast(errMsg(e)));
    queues[path] = next;
    return next;
  }

  const store = (SH.store = {
    mode: "loading",

    // the saved copy, read before the first paint
    prime: readCache,

    async init(onChange0) {
      const onChange = () => {
        writeCache();
        onChange0();
      };
      changed = onChange;
      try {
        db = window.claude?.use ? await window.claude.use("db") : null;
      } catch {
        db = null;
      }
      if (!db) {
        this.mode = "offline";
        onChange();
        return;
      }
      this.mode = "live";

      LISTS.forEach((c) => {
        db.collection(c).onSnapshot(
          (snap) => {
            S[c] = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
            loaded.add(c);
            onChange();
          },
          () => {
            loaded.add(c);
            onChange();
          }
        );
      });

      Object.entries(DOCS).forEach(([key, path]) => {
        db.doc(path).onSnapshot(
          (d) => {
            S[key] = d.exists ? d.data() : {};
            onChange();
          },
          () => {}
        );
      });
    },

    ready() {
      return cached || (this.mode !== "loading" && (this.mode !== "live" || loaded.size >= LISTS.length));
    },

    canWrite() {
      return this.mode === "live";
    },

    add(coll, data) {
      if (!db) return U.toast(store.mode === "loading" ? "עוד רגע, הנתונים נטענים." : "מצב קריאה בלבד: השינוי לא נשמר.");
      const ref = db.collection(coll).doc();
      return queued(ref.path, () => ref.set(data));
    },

    update(coll, id, data) {
      if (!db) return U.toast(store.mode === "loading" ? "עוד רגע, הנתונים נטענים." : "מצב קריאה בלבד: השינוי לא נשמר.");
      const path = `${coll}/${id}`;
      return queued(path, () => db.doc(path).update(data));
    },

    remove(coll, id) {
      if (!db) return U.toast(store.mode === "loading" ? "עוד רגע, הנתונים נטענים." : "מצב קריאה בלבד: השינוי לא נשמר.");
      const path = `${coll}/${id}`;
      return queued(path, () => db.doc(path).delete());
    },

    // full replace of a single document (prefs, grades rows)
    put(path, data) {
      if (!db) return;
      return queued(path, () => db.doc(path).set(data));
    },

    // collections only one view needs (recordings, requests): one live listener,
    // opened the first time that view is drawn
    watch(coll) {
      if (!db || watched.has(coll)) return;
      watched.add(coll);
      db.collection(coll).onSnapshot(
        (snap) => {
          S[coll] = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
          changed();
        },
        () => {
          S[coll] = S[coll] || [];
          changed();
        }
      );
    },

    // a whole collection, read once (1000 is the store's largest page)
    async all(coll) {
      if (!db) return [];
      const snap = await db.collection(coll).limit(1000).get();
      return snap.docs.map((d) => ({ ...d.data(), id: d.id }));
    },

    // one document, or null
    async get(path) {
      if (!db) return null;
      const d = await db.doc(path).get();
      return d.exists ? d.data() : null;
    },

    // transcripts and course materials are big, so they are read on demand
    async sources(courseId) {
      if (!db) return [];
      try {
        const snap = await db.collection("sources").where("courseId", "==", courseId).get();
        return snap.docs.map((d) => ({ id: d.id, ...d.data() }));
      } catch {
        return [];
      }
    },

    // packed Moodle texts, read when a question is asked
    async library(where, coll = "library") {
      if (!db) return [];
      let q = db.collection(coll);
      Object.entries(where).forEach(([k, val]) => (q = q.where(k, "==", val)));
      const snap = await q.limit(200).get();
      return snap.docs.map((d) => d.data());
    },

    async allSources() {
      if (!db) return [];
      try {
        const snap = await db.collection("sources").limit(400).get();
        return snap.docs.map((d) => ({ id: d.id, ...d.data() }));
      } catch {
        return [];
      }
    },
  });

  // ---------- derived lookups ----------
  store.course = (id) => S.courses.find((c) => c.id === id);
  store.color = (id) => store.course(id)?.color || "var(--faint)";
  store.semesterCourses = () =>
    S.courses
      .filter((c) => c.kind !== "general")
      .sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
  store.generalCourses = () => S.courses.filter((c) => c.kind === "general");
  // labels and ids written once by the setup skill into system/config
  store.cfg = (key, fallback) => (S.config && S.config[key]) || fallback;
})();
