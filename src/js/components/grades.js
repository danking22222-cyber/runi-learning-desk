// Grades and weighted average. Grades come from Moodle; credits you set once.
(function () {
  const U = SH.utils;
  const st = SH.store;

  function rows() {
    return st.semesterCourses().concat(st.generalCourses()).map((c) => {
      const g = SH.state.grades.find((x) => x.id === c.id) || {};
      return { c, grade: g.grade ?? "", credits: g.credits ?? c.credits ?? "" };
    });
  }

  // ---------- grade items from Moodle (collection "gradeitems", one document per course) ----------
  const TYPE = { quiz: "בוחן", exam: "מבחן", assign: "מטלה", assignment: "מטלה", forum: "פורום", attendance: "נוכחות", total: "ציון כולל", course: "ציון כולל", other: "אחר" };
  const has = (x) => x !== undefined && x !== null && x !== "" && x !== "-";
  const when = (d) => {
    if (!has(d)) return "";
    if (/^\d{4}-\d\d-\d\d/.test(d)) return String(d).slice(0, 10);
    const n = +d;
    return n > 0 ? U.iso(new Date(n < 1e12 ? n * 1000 : n)) : String(d);
  };
  const percent = (i) => {
    let p = parseFloat(i.percent);
    if (isNaN(p) && +i.max > 0 && has(i.grade)) p = (+i.grade / +i.max) * 100;
    return isNaN(p) ? "" : Math.round(p * 10) / 10 + "%";
  };

  // the items of one course, cleaned up; `docs` defaults to what the page has
  SH.gradeItems = (courseId, docs = SH.state.gradeitems || []) => {
    const doc = docs.find((d) => d.id === courseId);
    return (Array.isArray(doc?.items) ? doc.items : [])
      .filter((i) => i && i.name)
      .map((i) => ({
        name: String(i.name),
        type: TYPE[String(i.type || "").toLowerCase()] || String(i.type || ""),
        grade: has(i.grade) ? String(i.grade) : "",
        max: has(i.max) ? String(i.max) : "",
        percent: percent(i),
        date: when(i.date),
        feedback: String(i.feedback || "").replace(/<[^>]*>/g, " ").replace(/[ \t]+/g, " ").trim(),
      }));
  };

  const itemRows = (items) =>
    `<ul class="fl">${items
      .map((i) => {
        const meta = [i.type, i.date ? U.short(i.date) : "", i.percent].filter(Boolean).map(U.esc).join(" · ");
        const score = i.grade ? `<bdi dir="ltr">${U.esc(i.grade)}${i.max ? " / " + U.esc(i.max) : ""}</bdi>` : '<span class="muted">עוד אין ציון</span>';
        return `<li class="fl-row">
          <span class="fl-main"><b>${U.esc(i.name)}</b>${meta ? `<span class="muted small">${meta}</span>` : ""}${i.feedback ? `<span class="small gi-fb">משוב: ${U.esc(i.feedback)}</span>` : ""}</span>
          <span class="fl-act gi-score">${score}</span>
        </li>`;
      })
      .join("")}</ul>`;

  SH.ui.courseGrades = function (course) {
    st.watch("gradeitems");
    const items = SH.gradeItems(course.id);
    if (!items.length) return "";
    return `<section class="card">
      <div class="card-h"><h2>ציונים בקורס</h2><span class="muted small">מהמודל</span></div>
      <div class="card-b">${itemRows(items)}</div>
    </section>`;
  };

  function breakdown(list) {
    st.watch("gradeitems");
    const parts = list
      .map((r) => {
        const items = SH.gradeItems(r.c.id);
        return items.length ? `<h3 class="gi-course">${U.esc(r.c.name)}</h3>${itemRows(items)}` : "";
      })
      .join("");
    return parts ? `<div class="card-b">${parts}</div>` : "";
  }

  SH.ui.grades = function () {
    const list = rows();
    let sum = 0;
    let w = 0;
    list.forEach((r) => {
      const g = parseFloat(r.grade);
      const k = parseFloat(r.credits);
      if (!isNaN(g) && !isNaN(k) && k > 0) {
        sum += g * k;
        w += k;
      }
    });
    const avg = w ? (sum / w).toFixed(1) : "—";

    return `<section class="card">
      <div class="card-h"><h2>ציונים וממוצע</h2><div><span class="muted small">ממוצע משוקלל</span> <span class="big-num">${avg}</span></div></div>
      <div class="scrollx"><table class="grades">
        <thead><tr><th>קורס</th><th>ציון</th><th>נקודות זכות</th></tr></thead>
        <tbody>${list
          .map(
            (r) => `<tr>
              <td><span class="cpill"><i class="dot" style="background:${U.esc(r.c.color)}"></i>${U.esc(r.c.name)}</span></td>
              <td><input class="inp" type="number" min="0" max="100" id="gr-${U.esc(r.c.id)}" data-change="grade" data-id="${U.esc(r.c.id)}" value="${U.esc(r.grade)}" placeholder="—" aria-label="ציון"></td>
              <td><input class="inp" type="number" min="0" step="0.5" id="cr-${U.esc(r.c.id)}" data-change="credits" data-id="${U.esc(r.c.id)}" value="${U.esc(r.credits)}" placeholder="—" aria-label="נקודות זכות"></td>
            </tr>`
          )
          .join("")}</tbody>
      </table></div>
      ${breakdown(list)}
      <div class="legend">ציונים שיתפרסמו במודל ייכנסו לכאן אוטומטית. אפשר גם להזין ידנית.</div>
    </section>`;
  };

  function save(id, patch) {
    const cur = SH.state.grades.find((x) => x.id === id) || {};
    const next = { grade: cur.grade ?? "", credits: cur.credits ?? "", ...patch };
    st.put("grades/" + id, next);
  }

  SH.changes = SH.changes || {};
  SH.changes.grade = (el) => save(el.dataset.id, { grade: el.value });
  SH.changes.credits = (el) => save(el.dataset.id, { credits: el.value });
})();
