// Exams and quizzes for one course, each with its preparation package:
// topic map, flashcards, analysis of sample exams, practice exams.
(function () {
  const U = SH.utils;
  const KIND = { exam: "מבחן", quiz: "בוחן", deadline: "הגשה", meeting: "מפגש" };
  const KCOLOR = { exam: "var(--t-required)", quiz: "var(--warn)", deadline: "#8e4fd6", meeting: "var(--accent)" };
  const view = (SH.view.exams = SH.view.exams || { open: {} });

  function topicMap(course, ev) {
    const topics = (course.topics || []).filter((t) => !t.date || t.date <= ev.date);
    if (!topics.length) return '<p class="muted small">מפת הנושאים תיבנה מהסילבוס ומהסיכומים, ותתעדכן אחרי כל שיעור.</p>';
    return topics
      .map((t) => {
        const tag = t.notOnExam
          ? '<span class="pill gray">לא במבחן</span>'
          : t.emphasis === "high"
            ? '<span class="pill red">הודגש</span>'
            : "";
        return `<div class="topic"><span class="nm">${U.esc(t.name)}</span>${tag}${t.lesson ? `<button class="btn ghost sm" data-act="go" data-page="course" data-id="${U.esc(course.id)}" data-tab="sums">שיעור ${U.esc(t.lesson)}</button>` : ""}</div>`;
      })
      .join("");
  }

  function prep(course, ev) {
    const cards = SH.state.flashcards.filter((f) => f.courseId === course.id).length;
    return `<div class="prep">
      <div><h3 style="font-size:14px;margin-bottom:8px">מפת חומר</h3>${topicMap(course, ev)}</div>
      <div><h3 style="font-size:14px;margin-bottom:6px">כרטיסיות</h3>
        <p class="muted small" style="margin:0 0 8px">${cards ? `${cards} כרטיסיות מכל השיעורים עד עכשיו.` : "כרטיסיות ייווצרו אחרי כל סיכום."}</p>
        ${cards ? `<button class="btn sm" data-act="go" data-page="course" data-id="${U.esc(course.id)}" data-tab="cards">לתרגול כרטיסיות</button>` : ""}
      </div>
      <div><h3 style="font-size:14px;margin-bottom:6px">ניתוח מבחנים לדוגמה</h3>
        ${course.examAnalysis ? `<div class="md" style="border:0;padding:0">${U.md(course.examAnalysis)}</div>` : '<p class="muted small" style="margin:0">כשיעלו למודל מבחנים לדוגמה, יופיעו כאן הנושאים החוזרים, המשקל של כל נושא ודפוסי השאלות, ומבחני תרגול שנבנו לפיהם.</p>'}
      </div>
    </div>`;
  }

  // ---------- exam highlights: what was said will or will not be on the exam ----------
  const plain = (s) => String(s || "").toLowerCase().replace(/[\u0591-\u05c7]/g, "").replace(/[^a-z0-9א-ת]+/g, " ").trim();

  function highlights(course) {
    const doc = (SH.state.examnotes || []).find((d) => d.id === course.id);
    const out = { will: [], wont: [] };
    const add = (type, item) => {
      const key = plain(item.text);
      if (key && !out[type].some((x) => plain(x.text) === key)) out[type].push(item);
    };
    (Array.isArray(doc?.items) ? doc.items : [])
      .filter((i) => i && i.text)
      .sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")))
      .forEach((i) => add(i.type === "wont" ? "wont" : "will", i));
    (course.topics || []).forEach((t) => {
      if (!t || !t.name || !(t.notOnExam || t.emphasis === "high")) return;
      const type = t.notOnExam ? "wont" : "will";
      // a topic that a note already talks about is not listed twice
      const name = plain(t.name);
      if (name.includes(" ") && out[type].some((x) => ` ${plain(x.text)} `.includes(` ${name} `))) return;
      add(type, { text: t.name, source: t.lesson ? `שיעור ${t.lesson}` : "מפת החומר", date: t.date });
    });
    return out;
  }

  const GROUPS = [
    ["will", "יהיה / עשוי להיות במבחן"],
    ["wont", "לא יהיה במבחן"],
  ];
  const origin = (i) => [i.source, U.parse(String(i.date || "")) && /^\d{4}-\d\d-\d\d/.test(i.date) ? U.short(i.date) : ""].filter(Boolean).join(" · ");

  function highlightList(h, tag) {
    return GROUPS.filter(([k]) => h[k].length)
      .map(
        ([k, label]) => `<${tag} class="xn-h ${k}">${label}</${tag}><ul class="xn">${h[k]
          .map((i) => `<li>${U.esc(i.text)}${origin(i) ? `<br><small class="muted">${U.esc(origin(i))}</small>` : ""}</li>`)
          .join("")}</ul>`
      )
      .join("");
  }

  function highlightCard(course) {
    SH.store.watch("examnotes");
    const h = highlights(course);
    const any = h.will.length || h.wont.length;
    return `<section class="card">
      <div class="card-h"><h2>דגשים למבחן</h2>${any && SH.services.downloads ? `<button class="btn sm" data-act="pdfNotes" data-id="${U.esc(course.id)}">שמירה כ-PDF</button>` : ""}</div>
      <div class="card-b">${any ? highlightList(h, "h3") : '<div class="empty"><b>עוד אין דגשים למבחן</b>כשמרצה או מתרגל יאמרו מה יהיה במבחן ומה לא, זה יופיע כאן.</div>'}</div>
    </section>`;
  }

  SH.actions.pdfNotes = (el) => {
    const course = SH.store.course(el.dataset.id);
    if (!course) return;
    const name = course.short || course.name;
    SH.pdf.save({ title: `דגשים למבחן: ${name}`, meta: `נכון ל-${U.long(U.today())}`, html: highlightList(highlights(course), "h2") });
  };

  SH.ui.exams = function (course) {
    const list = SH.state.events.filter((e) => e.courseId === course.id).sort(U.byDate);
    const top = highlightCard(course);
    const grades = SH.ui.courseGrades(course);
    if (!list.length) {
      return `${top}<section class="card"><div class="empty"><b>אין מועדים רשומים לקורס</b>מבחנים, בחנים והגשות ייכנסו לכאן מהמודל, מהודעות המרצים ומהסילבוס.</div></section>${grades}`;
    }
    return `${top}<div class="sums">${list
      .map((e) => {
        const c = U.countdown(e.date, e.time);
        const canPrep = e.kind === "exam" || e.kind === "quiz";
        const open = view.open[e.id];
        return `<div class="exam">
          <div class="exam-h">
            <div class="cd-num" style="color:${KCOLOR[e.kind] || "var(--fg)"}">${c ? c.n : "✓"}<small>${c ? c.u : "עבר"}</small></div>
            <div style="flex:1;min-width:180px">
              <span class="pill" style="background:${KCOLOR[e.kind]};color:#fff">${KIND[e.kind] || ""}</span>
              <div style="font-weight:500;margin-top:4px">${U.esc(e.title)}</div>
              <div class="muted small">${U.long(e.date)}${e.time ? " · " + U.esc(e.time) : ""}${e.details ? " · " + U.esc(e.details) : ""}</div>
            </div>
            ${canPrep && c ? `<button class="btn ${open ? "" : "primary"} sm" data-act="togglePrep" data-id="${U.esc(e.id)}">${open ? "סגור" : "חבילת הכנה"}</button>` : ""}
          </div>
          ${canPrep && open ? prep(course, e) : ""}
        </div>`;
      })
      .join("")}</div>${grades}`;
  };

  SH.actions.togglePrep = (el) => {
    view.open[el.dataset.id] = !view.open[el.dataset.id];
    SH.render();
  };
})();
