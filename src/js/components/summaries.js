// Lesson summaries for one course, numbered in the order the lessons happened.
// The list works as a table of contents; the open lesson is laid out as a
// paper page on the desk.
(function () {
  const U = SH.utils;
  const view = (SH.view.sums = SH.view.sums || { open: null });

  function page(s, c) {
    const meta = [U.long(s.date), s.mode, s.lecturer, s.duration].filter(Boolean).map(U.esc).join(" · ");
    const isTut = /^תרגול/.test(String(s.title || ""));
    return `<div class="page-wrap"><article class="page">
      <header class="page-run"><span class="c">${U.esc(c ? c.short || c.name : "")}</span><span>${isTut ? "תרגול לשיעור" : "שיעור"} ${U.esc(s.lesson || "")}</span></header>
      <h2 class="page-title">${U.esc(s.title)}</h2>
      <div class="page-meta">${meta}</div>
      ${SH.services.downloads && s.body ? `<div class="page-tools"><button class="btn sm" data-act="pdfSum" data-id="${U.esc(s.id)}">שמירה כ-PDF</button></div>` : ""}
      <div class="md">${U.md(s.body)}</div>
      <footer class="page-foot">${U.esc(s.lesson || "")}</footer>
    </article></div>`;
  }

  SH.actions.pdfSum = (el) => {
    const s = SH.state.summaries.find((x) => x.id === el.dataset.id);
    if (!s) return;
    const c = SH.store.course(s.courseId);
    const course = c ? c.short || c.name : "";
    SH.pdf.save({
      title: s.title || `סיכום שיעור ${s.lesson || ""}`,
      meta: [course, s.lesson ? `שיעור ${s.lesson}` : "", U.long(s.date), s.lecturer].filter(Boolean).join(" · "),
      markdown: s.body,
      filename: [course, s.lesson ? `שיעור ${s.lesson}` : "", s.title].filter(Boolean).join(" - "),
    });
  };

  const length = (sec) => {
    const m = Math.round((+sec || 0) / 60);
    return m ? `${m} דק׳` : "";
  };

  // recordings the bot found that have no summary yet; a click leaves a request for its next run
  function waiting(courseId) {
    SH.store.watch("recordings");
    SH.store.watch("requests");
    const done = new Set(SH.state.summaries.map((s) => s.panoptoId).filter(Boolean));
    const reqs = new Map((SH.state.requests || []).map((r) => [r.id, r]));
    // older than 45 days drops off the list, unless a request for it is still waiting
    const since = U.iso(U.addDays(new Date(), -45));
    const recs = (SH.state.recordings || [])
      .filter((r) => r.courseId === courseId && !done.has(r.id))
      .filter((r) => !r.date || r.date >= since || reqs.get(r.id)?.status === "open")
      .sort((a, b) => U.byDate(b, a));
    const ask = (r, label) =>
      SH.store.canWrite() ? `<button class="btn sm" data-act="sumRequest" data-id="${U.esc(r.id)}" aria-label="${label}: ${U.esc(r.name)}">${label}</button>` : "";
    const state = (r, q) => {
      if (!q) return ask(r, "סכם");
      if (q.status === "failed") return `<span class="pill red">נכשל</span>${ask(r, "נסה שוב")}`;
      if (q.status === "done") return '<span class="pill green">סוכם</span>';
      return '<span class="pill amber">ממתין לריצה הבאה (07:42 / 19:42)</span>';
    };
    const rows = recs
      .map((r) => {
        const q = reqs.get(r.id);
        return `<li class="fl-row">
          <span class="fl-main"><b>${U.esc(r.name)}</b><span class="muted small">${[U.long(r.date), length(r.dur)].filter(Boolean).map(U.esc).join(" · ")}</span>${q && q.status === "failed" && q.note ? `<span class="small fl-note">${U.esc(q.note)}</span>` : ""}</span>
          <span class="fl-act">${state(r, q)}</span>
        </li>`;
      })
      .join("");
    return `<section class="card">
      <div class="card-h"><h2>הקלטות שלא סוכמו</h2>${recs.length ? `<span class="muted small">${recs.length}</span>` : ""}</div>
      <div class="card-b">
        <p class="muted small fl-explain">סיכום נעשה לפי בקשה: לוחצים "סכם" ליד הקלטה, והבוט מסכם אותה בריצה הבאה (07:42 / 19:42).</p>
        ${rows ? `<ul class="fl">${rows}</ul>` : '<p class="muted">אין כרגע הקלטות שמחכות לסיכום.</p>'}
      </div>
    </section>`;
  }

  SH.actions.sumRequest = (el) => {
    const r = (SH.state.recordings || []).find((x) => x.id === el.dataset.id);
    if (!r) return;
    SH.store.put("requests/" + r.id, { courseId: r.courseId, status: "open", createdAt: Date.now() });
  };

  SH.ui.summaries = function (courseId) {
    const c = SH.store.course(courseId);
    const list = SH.state.summaries
      .filter((s) => s.courseId === courseId)
      .sort((a, b) => (+a.lesson || 0) - (+b.lesson || 0) || U.byDate(a, b));

    if (!list.length) {
      return `<section class="card"><div class="empty"><b>עוד אין סיכומים לקורס הזה</b>
        בקש סיכום להקלטה מהרשימה שלמטה, והוא יופיע כאן.</div></section>${waiting(courseId)}`;
    }

    const known = list.find((s) => s.id === view.open);
    if (!view.open || (view.open !== "__none__" && !known)) view.open = list[list.length - 1].id;

    return `<div class="sums" style="--cc:${U.esc(c?.color || "")}">${list
      .map((s) => {
        const open = view.open === s.id;
        return `<div class="sum">
          <button class="sum-h" data-act="openSum" data-id="${U.esc(s.id)}" aria-expanded="${open}">
            <span class="lnum">${U.esc(s.lesson || "–")}<small>שיעור</small></span>
            <span class="tt"><b>${U.esc(s.title)}</b><span class="muted small">${U.long(s.date)}${s.mode ? " · " + U.esc(s.mode) : ""}${s.lecturer ? " · " + U.esc(s.lecturer) : ""}</span></span>
            ${s.duration ? `<span class="pill gray">${U.esc(s.duration)}</span>` : ""}
          </button>
          ${open ? page(s, c) : ""}
        </div>`;
      })
      .join("")}</div>${waiting(courseId)}`;
  };

  SH.actions.openSum = (el) => {
    view.open = view.open === el.dataset.id ? "__none__" : el.dataset.id;
    SH.render();
  };
})();
