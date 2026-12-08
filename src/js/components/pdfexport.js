// "Save as PDF". The artifact frame blocks printing, so the pages are drawn here on canvases
// and packed into a small PDF of JPEG pages. All text is drawn with the browser's own shaping:
// whole runs with fillText, never letter by letter. A line in one style is drawn in one call;
// a line with bold, code or a formula is cut into runs and ordered by the bidi rules below.
(function () {
  const U = SH.utils;

  // A4 in points; the canvas is 2.5 pixels per point (180 dpi)
  const PW = 595.28;
  const PH = 841.89;
  const SCALE = 2.5;
  const MX = 48; // side margins
  const TOP = 46;
  const BOTTOM = PH - 52;
  const WIDTH = PW - MX * 2;
  const SANS = 'Rubik, "Segoe UI", "Arial Hebrew", Arial, sans-serif';
  const MONO = 'Consolas, "Courier New", monospace';
  const INK = "#1c1c1f";
  const HEAD = "#012b53";
  const SOFT = "#6b6b73";
  const RULE = "#c9ccd3";

  // ---------- bidi (the parts of the Unicode algorithm that plain text needs) ----------
  const HEB = /[֐-׿יִ-ﭏ]/;
  const typeOf = (c) => {
    if (/[֑-ׇֽֿׁׂׅׄ]/.test(c)) return "NSM";
    if (/[֐-ࣿיִ-﷿‏]/.test(c)) return "R";
    if (/[0-9]/.test(c)) return "EN";
    if (/[+\-−]/.test(c)) return "ES";
    if (/[#$%¢-¥°‰₠-⃏]/.test(c)) return "ET";
    if (/[,./: ]/.test(c)) return "CS";
    if (/\p{M}/u.test(c)) return "NSM";
    if (/[\p{L}‎]/u.test(c)) return "L";
    return "ON";
  };
  const PAIRS = { "(": ")", "[": "]", "{": "}" };

  // embedding level of every character; base is 1 (right to left) or 0
  function levels(chars, base) {
    const e = base ? "R" : "L";
    const t = chars.map(typeOf);
    const n = t.length;
    for (let i = 0; i < n; i++) if (t[i] === "NSM") t[i] = i ? t[i - 1] : e;
    for (let i = 1; i < n - 1; i++) if ((t[i] === "ES" || t[i] === "CS") && t[i - 1] === "EN" && t[i + 1] === "EN") t[i] = "EN";
    for (let i = 0; i < n; i++) {
      if (t[i] !== "ET") continue;
      let j = i;
      while (j < n && t[j] === "ET") j++;
      if (t[i - 1] === "EN" || t[j] === "EN") t.fill("EN", i, j);
      i = j - 1;
    }
    let strong = e;
    for (let i = 0; i < n; i++) {
      if (t[i] === "ES" || t[i] === "ET" || t[i] === "CS") t[i] = "ON";
      if (t[i] === "R" || t[i] === "L") strong = t[i];
      else if (t[i] === "EN" && strong === "L") t[i] = "L";
    }
    const dir = (x) => (x === "L" ? "L" : x === "R" || x === "EN" ? "R" : null);
    // bracket pairs take one direction
    const open = [];
    const pairs = [];
    chars.forEach((c, i) => {
      if (PAIRS[c]) open.push([PAIRS[c], i]);
      else if (c === ")" || c === "]" || c === "}") {
        for (let k = open.length - 1; k >= 0; k--)
          if (open[k][0] === c) {
            pairs.push([open[k][1], i]);
            open.length = k;
            break;
          }
      }
    });
    pairs.sort((a, b) => a[0] - b[0]);
    for (const [a, b] of pairs) {
      let same = false;
      let other = false;
      for (let i = a + 1; i < b; i++) {
        const d = dir(t[i]);
        if (d === e) same = true;
        else if (d) other = true;
      }
      let set = null;
      if (same) set = e;
      else if (other) {
        let before = e;
        for (let i = a - 1; i >= 0; i--)
          if (dir(t[i])) {
            before = dir(t[i]);
            break;
          }
        set = before === e ? e : before;
      }
      if (set) t[a] = t[b] = set;
    }
    for (let i = 0; i < n; i++) {
      if (t[i] !== "ON") continue;
      let j = i;
      while (j < n && t[j] === "ON") j++;
      const a = i ? dir(t[i - 1]) : e;
      const b = j < n ? dir(t[j]) : e;
      t.fill(a === b ? a : e, i, j);
      i = j - 1;
    }
    return t.map((x) => (base ? (x === "R" ? 1 : 2) : x === "R" ? 1 : x === "EN" ? 2 : 0));
  }

  // formulas inside Hebrew text are kept left to right as one piece: [start, end) ranges
  const OPERATOR = /[=≠≤≥≈∑∫±×÷→⇒∝]|[\p{L}\p{N})\]²³]\s*[+*^<>]\s*[\p{L}\p{N}(√\-]|[\p{L}\p{N})]\s+[-−/]\s+[\p{L}\p{N}(]/u;
  const EDGE_START = /^[\s=≠≤≥≈+*/^<>→⇒∝×÷.,:;!?"'״׳–—\)\]\}]+/;
  const EDGE_END = /[\s=≠≤≥≈+\-−*/^<>→⇒∝×÷.,:;?"'״׳–—\(\[\{]+$/;
  function formulas(text) {
    const out = [];
    for (const m of text.matchAll(/[^֐-׿\n]+/g)) {
      let a = m.index;
      let s = m[0];
      const trim = () => {
        // a hyphen glued to a Hebrew prefix ("ה-x") is not a minus sign
        if (/^[-־]/.test(s) && HEB.test(text[a - 1] || "")) (s = s.slice(1)), a++;
        const lead = EDGE_START.exec(s);
        if (lead) (s = s.slice(lead[0].length)), (a += lead[0].length);
        s = s.replace(EDGE_END, "");
      };
      trim();
      // brackets that open or close outside the formula stay outside
      for (let again = true; again; ) {
        again = false;
        const bal = (o, c) => s.split(o).length - s.split(c).length;
        for (const [o, c] of Object.entries(PAIRS)) {
          if (bal(o, c) > 0 && s.startsWith(o)) (s = s.slice(1)), a++, (again = true);
          if (bal(o, c) < 0 && s.endsWith(c)) (s = s.slice(0, -1)), (again = true);
        }
        if (again) trim();
      }
      if (s && /[\p{L}\p{N}]/u.test(s) && OPERATOR.test(s)) out.push([a, a + s.length]);
    }
    // a negative number keeps its minus sign on the left, as it is read in a formula
    for (const m of text.matchAll(/(?<=^|[\s(\[])[-−]\d+(?:[.,]\d+)*%?/g))
      if (!out.some(([a, b]) => m.index >= a && m.index < b)) out.push([m.index, m.index + m[0].length]);
    return out;
  }

  // ---------- HTML to blocks ----------
  // a run: {t: text, b: bold, code, shift: 1 superscript / -1 subscript}; "\n" is a line break
  const BLOCK = /^(P|H[1-6]|UL|OL|TABLE|BLOCKQUOTE|PRE|HR|DIV|SECTION|ARTICLE|DETAILS|FIGURE)$/;

  function inline(node, style, out) {
    if (node.nodeType === 3) {
      const t = node.nodeValue.replace(/\s+/g, " ");
      if (t) out.push({ ...style, t });
      return out;
    }
    if (node.nodeType !== 1) return out;
    const tag = node.tagName;
    if (tag === "BR") out.push({ ...style, t: "\n" });
    else if (tag === "IMG") node.alt && out.push({ ...style, t: node.alt });
    else if (tag === "INPUT") out.push({ ...style, t: node.checked ? "☑ " : "☐ " });
    else {
      const s = { ...style };
      if (tag === "STRONG" || tag === "B" || tag === "TH") s.b = true;
      if (tag === "CODE") s.code = true;
      if (tag === "SUP") s.shift = 1;
      if (tag === "SUB") s.shift = -1;
      node.childNodes.forEach((n) => inline(n, s, out));
    }
    return out;
  }

  function blocks(parent, out, ctx) {
    let loose = [];
    const flush = () => {
      if (loose.some((r) => r.t.trim())) out.push({ kind: "p", runs: loose, ...ctx });
      loose = [];
    };
    parent.childNodes.forEach((n) => {
      const tag = n.nodeType === 1 ? n.tagName : "";
      if (!BLOCK.test(tag)) return inline(n, {}, loose);
      flush();
      if (tag === "P") out.push({ kind: "p", runs: inline(n, {}, []), ...ctx });
      else if (tag[0] === "H" && tag !== "HR") out.push({ kind: "h", level: +tag[1], runs: inline(n, { b: true }, []), ...ctx });
      else if (tag === "HR") out.push({ kind: "hr", ...ctx });
      else if (tag === "PRE") out.push({ kind: "pre", text: n.textContent.replace(/\n+$/, ""), ...ctx });
      else if (tag === "BLOCKQUOTE") blocks(n, out, { ...ctx, indent: (ctx.indent || 0) + 14, quote: true });
      else if (tag === "UL" || tag === "OL") {
        let num = +n.getAttribute("start") || 1;
        for (const li of n.children) {
          const inner = [];
          blocks(li, inner, { ...ctx, indent: (ctx.indent || 0) + 18, tight: true });
          const marker = tag === "OL" ? num++ + "." : "•";
          const first = inner[0];
          if (first && first.kind === "p") first.marker = marker;
          else inner.unshift({ kind: "p", runs: [], marker, ...ctx, indent: (ctx.indent || 0) + 18, tight: true });
          out.push(...inner);
        }
      } else if (tag === "TABLE") {
        const rows = [...n.querySelectorAll("tr")].map((tr) => ({
          head: !!tr.closest("thead") || [...tr.children].every((c) => c.tagName === "TH"),
          cells: [...tr.children].map((c) => inline(c, {}, [])),
        }));
        if (rows.length) out.push({ kind: "table", rows, ...ctx });
      } else blocks(n, out, ctx);
    });
    flush();
    return out;
  }

  // ---------- measuring and line breaking ----------
  let meter = null;
  const fontOf = (r, size) => `${r.b ? 700 : 400} ${r.shift ? size * 0.7 : size}px ${r.code ? MONO : SANS}`;
  function widthOf(text, run, size) {
    meter.font = fontOf(run, size);
    return meter.measureText(text).width;
  }
  const styleKey = (r) => `${r.b ? 1 : 0}${r.code ? 1 : 0}${r.shift || 0}`;

  // a paragraph as characters with a style and a bidi level each
  function paragraph(runs, forceBase) {
    const chars = [];
    const style = [];
    let space = true;
    for (const r of runs)
      for (const c of Array.from(r.t)) {
        if (c === " " && space) continue;
        space = c === " " || c === "\n";
        chars.push(c);
        style.push(r);
      }
    let text = chars.join("");
    // $...$ is shown without the dollar signs, as one left-to-right formula
    const fixed = [];
    const drop = new Set();
    const at = (unit) => Array.from(text.slice(0, unit)).length;
    for (const m of text.matchAll(/\$([^$\n֐-׿]*[\\=^_{}+][^$\n֐-׿]*)\$/g)) {
      const a = at(m.index);
      const b = at(m.index + m[0].length);
      drop.add(a).add(b - 1);
      fixed.push([a + 1, b - 1]);
    }
    const base = forceBase ?? (HEB.test(text) ? 1 : 0);
    const level = levels(chars, base);
    const atom = new Array(chars.length).fill(0);
    let k = 0;
    const isolate = (a, b) => {
      k++;
      for (let i = a; i < b; i++) {
        level[i] = 2;
        atom[i] = k;
      }
    };
    if (base) {
      formulas(text).forEach(([a, b]) => isolate(at(a), at(b)));
      // code that has no Hebrew in it is left to right too
      for (let i = 0; i < chars.length; i++) {
        if (!style[i].code) continue;
        let j = i;
        while (j < chars.length && style[j] === style[i]) j++;
        if (!HEB.test(chars.slice(i, j).join(""))) isolate(i, j);
        i = j - 1;
      }
      fixed.forEach(([a, b]) => isolate(a, b));
    }
    const keep = (arr) => arr.filter((_, i) => !drop.has(i));
    return { chars: keep(chars), style: keep(style), level: keep(level), atom: keep(atom), base };
  }

  // the runs of one style and level between two positions, in logical order
  function pieces(p, a, b) {
    const out = [];
    for (let i = a; i < b; i++) {
      const last = out[out.length - 1];
      if (last && last.level === p.level[i] && styleKey(last.run) === styleKey(p.style[i])) last.text += p.chars[i];
      else out.push({ text: p.chars[i], level: p.level[i], run: p.style[i] });
    }
    return out;
  }

  const span = (p, a, b, size) => pieces(p, a, b).reduce((s, x) => s + widthOf(x.text, x.run, size), 0);

  // greedy wrap by words; a formula stays on one line when it fits
  function wrap(p, size, max) {
    const words = [];
    let a = 0;
    const n = p.chars.length;
    for (let i = 0; i <= n; i++) {
      const c = p.chars[i];
      const formulaSpace = c === " " && p.atom[i] && p.atom[i - 1] === p.atom[i] && p.atom[i + 1] === p.atom[i];
      if (i === n || c === "\n" || (c === " " && !formulaSpace)) {
        words.push({ a, b: i, nl: c === "\n" });
        a = i + 1;
      }
    }
    const lines = [];
    let from = null;
    let to = 0;
    const push = () => {
      if (from != null) lines.push([from, to]);
      from = null;
    };
    const place = (w) => {
      if (w.b <= w.a) return;
      if (from != null && span(p, from, w.b, size) <= max) return (to = w.b);
      push();
      // too long for a line of its own: first at the formula's spaces, then anywhere
      if (span(p, w.a, w.b, size) > max) {
        if (p.chars.slice(w.a, w.b).includes(" ")) {
          let s = w.a;
          for (let i = w.a; i <= w.b; i++)
            if (i === w.b || p.chars[i] === " ") {
              place({ a: s, b: i });
              s = i + 1;
            }
          return;
        }
        let s = w.a;
        for (let i = w.a + 1; i <= w.b; i++)
          if (i - s > 1 && span(p, s, i, size) > max) {
            lines.push([s, i - 1]);
            s = i - 1;
          }
        from = s;
        to = w.b;
        return;
      }
      from = w.a;
      to = w.b;
    };
    words.forEach((w) => {
      place(w);
      if (w.nl) {
        if (from == null) lines.push([w.b, w.b]);
        push();
      }
    });
    push();
    return lines;
  }

  // draws one line so that it ends at `right` (or starts at `left`)
  function drawLine(g, p, [a, b], size, right, y, color, left) {
    const list = pieces(p, a, b);
    if (!list.length) return;
    list.forEach((x) => (x.w = widthOf(x.text, x.run, size)));
    const total = list.reduce((s, x) => s + x.w, 0);
    let x = left != null ? left : right - total;
    g.textAlign = "left";
    g.textBaseline = "alphabetic";
    // one style and nothing forced: the browser orders the whole line by itself
    const one = list.every((q) => styleKey(q.run) === styleKey(list[0].run)) && !p.atom.slice(a, b).some(Boolean);
    let order = list;
    if (one) {
      const text = p.chars.slice(a, b).join("");
      const w = widthOf(text, list[0].run, size);
      order = [{ text, level: p.base, run: list[0].run, w }];
      x = left != null ? left : right - w;
    } else {
      order = list.slice();
      const top = Math.max(...order.map((q) => q.level));
      for (let lv = top; lv >= 1; lv--)
        for (let i = 0; i < order.length; i++) {
          if (order[i].level < lv) continue;
          let j = i;
          while (j < order.length && order[j].level >= lv) j++;
          order.splice(i, j - i, ...order.slice(i, j).reverse());
          i = j;
        }
    }
    for (const q of order) {
      g.font = fontOf(q.run, size);
      g.direction = q.level % 2 ? "rtl" : "ltr";
      g.fillStyle = color;
      g.fillText(q.text, x, y - (q.run.shift ? q.run.shift * size * (q.run.shift > 0 ? 0.36 : 0.18) : 0));
      x += q.w;
    }
  }

  // ---------- layout: blocks to pages of drawing operations ----------
  function layout(list) {
    const pages = [[]];
    let y = TOP;
    const page = () => pages[pages.length - 1];
    const newPage = () => {
      pages.push([]);
      y = TOP;
    };
    const room = (h) => {
      if (y + h > BOTTOM && y > TOP) newPage();
    };
    const gap = (h) => {
      if (y > TOP) y += h;
    };

    list.forEach((blk, index) => {
      const indent = blk.indent || 0;
      const right = PW - MX - indent;
      const max = WIDTH - indent;
      const bar = (top, h) => blk.quote && page().push((g) => ((g.fillStyle = RULE), g.fillRect(PW - MX - indent + 6, top, 2.5, h)));

      if (blk.kind === "hr") {
        gap(8);
        room(10);
        const at = y + 4;
        page().push((g) => ((g.fillStyle = RULE), g.fillRect(MX, at, WIDTH, 0.8)));
        y += 12;
        return;
      }
      if (blk.kind === "table") return table(blk, right, max);
      if (blk.kind === "pre") {
        const size = 9.5;
        const lh = 14;
        gap(5);
        blk.text.split("\n").forEach((line) => {
          const p = paragraph([{ t: line.replace(/ /g, " ").replace(/\t/g, "  "), code: true }]);
          const rows = p.chars.length ? wrap(p, size, max - 12) : [[0, 0]];
          rows.forEach((r) => {
            room(lh);
            const at = y;
            page().push((g) => {
              g.fillStyle = "#f1f2f5";
              g.fillRect(right - max, at, max, lh + 0.5);
              drawLine(g, p, r, size, right - 6, at + 10, INK, p.base ? null : right - max + 6);
            });
            y += lh;
          });
        });
        y += 6;
        return;
      }

      const heading = blk.kind === "h";
      const size = blk.title ? 20 : heading ? [17, 15, 13, 12, 11.5, 11.5][blk.level - 1] : blk.small ? 9.5 : 11.5;
      const lh = size * 1.55;
      const color = blk.small || blk.quote ? SOFT : heading ? HEAD : INK;
      const p = paragraph(blk.runs);
      const lines = wrap(p, size, max);
      if (heading) gap(blk.title ? 0 : 10);
      // a heading is not left alone at the bottom of a page
      if (heading) room(lines.length * lh + (index < list.length - 1 ? 44 : 0));
      if (!lines.length && blk.marker) lines.push([0, 0]);
      lines.forEach((line, i) => {
        room(lh);
        const at = y;
        bar(at, lh);
        page().push((g) => {
          drawLine(g, p, line, size, right, at + size * 1.12, color);
          if (!i && blk.marker) {
            const m = paragraph([{ t: blk.marker }], 1);
            drawLine(g, m, [0, m.chars.length], size, right + 15, at + size * 1.12, color);
          }
        });
        y += lh;
      });
      y += blk.tight ? 2 : heading ? 3 : 7;
    });

    function table(blk, right, max) {
      const size = 10.5;
      const lh = 15.5;
      const pad = 6;
      const cols = Math.max(...blk.rows.map((r) => r.cells.length));
      if (!cols) return;
      const cells = blk.rows.map((r) => Array.from({ length: cols }, (_, i) => paragraph((r.cells[i] || []).map((x) => (r.head ? { ...x, b: true } : x)))));
      // like a browser: short columns keep their width, long ones share what is left
      const want = [];
      const least = [];
      for (let c = 0; c < cols; c++) {
        let w = 20;
        let m = 20;
        cells.forEach((row) => {
          const p = row[c];
          w = Math.max(w, span(p, 0, p.chars.length, size));
          p.chars
            .join("")
            .split(/\s+/)
            .forEach((word) => (m = Math.max(m, widthOf(word, { b: true }, size))));
        });
        want.push(w + pad * 2 + 1);
        least.push(Math.min(m, 150) + pad * 2 + 1);
      }
      const sum = (a) => a.reduce((s, x) => s + x, 0);
      let widths = want;
      if (sum(want) > max) {
        const spare = max - sum(least);
        const extra = sum(want) - sum(least);
        widths = spare > 0 ? least.map((m, i) => m + (spare * (want[i] - m)) / extra) : least.map((m) => (m * max) / sum(least));
      }
      const total = sum(widths);
      const rows = cells.map((row, i) => {
        const lines = row.map((p, c) => wrap(p, size, widths[c] - pad * 2));
        return { row, lines, n: Math.max(1, ...lines.map((l) => l.length)), head: blk.rows[i].head };
      });
      const heightOf = (n) => n * lh + 6;
      // draws lines [from, from+n) of a row; the first column is the right-most
      const put = (r, from, n) => {
        const at = y;
        const h = heightOf(n);
        page().push((g) => {
          if (r.head) {
            g.fillStyle = "#e9edf3";
            g.fillRect(right - total, at, total, h);
          }
          let x = right;
          r.row.forEach((p, c) => {
            const w = widths[c];
            g.strokeStyle = RULE;
            g.lineWidth = 0.7;
            g.strokeRect(x - w, at, w, h);
            r.lines[c].slice(from, from + n).forEach((line, i) => drawLine(g, p, line, size, x - pad, at + 3 + i * lh + size * 1.05, INK));
            x -= w;
          });
        });
        y += h;
      };
      const head = rows[0].head && rows[0].n < 8 ? rows[0] : null;
      const turn = (r) => {
        newPage();
        if (head && r !== head) put(head, 0, head.n);
      };
      gap(5);
      rows.forEach((r, i) => {
        // the header goes to the next page together with the first row
        const need = heightOf(r.n) + (r === head && rows[i + 1] ? heightOf(Math.min(rows[i + 1].n, 6)) : 0);
        const whole = BOTTOM - TOP - (head ? heightOf(head.n) : 0);
        if (need <= whole) {
          if (y + need > BOTTOM && y > TOP) turn(r);
          return put(r, 0, r.n);
        }
        // a row taller than a page continues, line by line
        let from = 0;
        while (from < r.n) {
          let fit = Math.floor((BOTTOM - y - 6) / lh);
          if (fit < 2) {
            turn(r);
            fit = Math.floor((BOTTOM - y - 6) / lh);
          }
          const n = Math.min(fit, r.n - from);
          put(r, from, n);
          from += n;
        }
      });
      y += 10;
    }
    return pages;
  }

  // ---------- the PDF file: one JPEG per page ----------
  const jpeg = (canvas) => new Promise((ok, no) => canvas.toBlob((b) => (b ? ok(b) : no(new Error("canvas"))), "image/jpeg", 0.9));

  function pdfFile(images, w, h, title) {
    const parts = [];
    const offsets = [];
    let at = 0;
    const enc = new TextEncoder();
    const put = (x) => {
      const b = typeof x === "string" ? enc.encode(x) : x;
      parts.push(b);
      at += b.length;
    };
    const obj = (id, body, stream) => {
      offsets[id] = at;
      put(`${id} 0 obj\n${body}\n`);
      if (stream) {
        put("stream\n");
        put(stream);
        put("\nendstream\n");
      }
      put("endobj\n");
    };
    put("%PDF-1.4\n");
    put(new Uint8Array([0x25, 0xe2, 0xe3, 0xcf, 0xd3, 0x0a]));
    const hex = "FEFF" + Array.from({ length: title.length }, (_, i) => title.charCodeAt(i).toString(16).padStart(4, "0")).join("");
    obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
    obj(2, `<< /Type /Pages /Count ${images.length} /Kids [${images.map((_, i) => `${4 + i * 3} 0 R`).join(" ")}] >>`);
    obj(3, `<< /Title <${hex}> >>`);
    images.forEach((img, i) => {
      const id = 4 + i * 3;
      const draw = enc.encode(`q ${PW} 0 0 ${PH} 0 0 cm /Im0 Do Q`);
      obj(id, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PW} ${PH}] /Resources << /XObject << /Im0 ${id + 2} 0 R >> >> /Contents ${id + 1} 0 R >>`);
      obj(id + 1, `<< /Length ${draw.length} >>`, draw);
      obj(id + 2, `<< /Type /XObject /Subtype /Image /Width ${w} /Height ${h} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${img.length} >>`, img);
    });
    const count = 4 + images.length * 3;
    const xref = at;
    put(`xref\n0 ${count}\n0000000000 65535 f \n`);
    for (let i = 1; i < count; i++) put(String(offsets[i]).padStart(10, "0") + " 00000 n \n");
    put(`trailer\n<< /Size ${count} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
    return new Blob(parts, { type: "application/pdf" });
  }

  // {title, meta, markdown | html} -> Blob. `html` must already be escaped.
  async function build({ title, meta, markdown, html }) {
    const t = document.createElement("template");
    t.innerHTML = html != null ? html : U.md(markdown);
    const list = [{ kind: "h", level: 1, title: true, runs: [{ t: String(title || ""), b: true }] }];
    if (meta) list.push({ kind: "p", small: true, runs: [{ t: String(meta) }] });
    list.push({ kind: "hr" });
    blocks(t.content, list, {});

    // the web font must be in before anything is measured, or widths and drawing disagree
    if (document.fonts?.load) {
      const text = "אבגabc123 " + t.content.textContent + (title || "") + (meta || "");
      const loading = Promise.all([400, 700].map((w) => document.fonts.load(`${w} 12px Rubik`, text))).catch(() => {});
      await Promise.race([loading, new Promise((ok) => setTimeout(ok, 4000))]);
    }

    const canvas = document.createElement("canvas");
    canvas.width = Math.round(PW * SCALE);
    canvas.height = Math.round(PH * SCALE);
    const g = canvas.getContext("2d", { alpha: false });
    meter = document.createElement("canvas").getContext("2d");
    const pages = layout(list);
    const images = [];
    for (let i = 0; i < pages.length; i++) {
      g.setTransform(SCALE, 0, 0, SCALE, 0, 0);
      g.fillStyle = "#fff";
      g.fillRect(0, 0, PW, PH);
      pages[i].forEach((op) => op(g));
      const foot = paragraph([{ t: `עמוד ${i + 1} מתוך ${pages.length}` }]);
      const range = [0, foot.chars.length];
      drawLine(g, foot, range, 9, PW / 2 + span(foot, ...range, 9) / 2, PH - 26, SOFT);
      images.push(new Uint8Array(await (await jpeg(canvas)).arrayBuffer()));
    }
    const out = pdfFile(images, canvas.width, canvas.height, String(title || ""));
    canvas.width = canvas.height = 0;
    return out;
  }

  const fileName = (s) =>
    (String(s || "")
      .replace(/\.(pdf|pptx?|docx?)$/i, "")
      .replace(/[\\/:*?"<>|\u0000-\u001f‎‏]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 80) || "summary") + ".pdf";

  let busy = false;
  async function save(opts) {
    if (!SH.services.downloads) return;
    if (busy) return U.toast("כבר מכין PDF…");
    busy = true;
    U.toast("מכין PDF…");
    try {
      const data = await build(opts);
      await SH.services.downloads.save({ filename: fileName(opts.filename || opts.title), data });
    } catch (e) {
      if (e?.code === "declined") return;
      if (e?.code === "rate_limited") U.toast("חלון ההורדה כבר פתוח. נסה שוב בעוד רגע.");
      else if (/unavailable|not_granted|capability_/.test(e?.code || "")) {
        SH.services.downloads = null;
        U.toast("אי אפשר להוריד קבצים מהתצוגה הזו.");
        SH.render();
      } else U.toast("לא הצלחתי להכין את ה-PDF.");
    } finally {
      busy = false;
    }
  }

  SH.pdf = { build, save };
})();
