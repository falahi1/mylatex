"""The window-size check: what lies outside the window or is cut off, read from the page in one script."""

# A control, a menu, a tab or a dialog that the user can see. Elements scrolled out of view inside a scrolling
# ancestor are left out (the user scrolls to them); a non-scrolling ancestor that cuts one off is a fault.
_SCRIPT = r"""
() => {
  const W = window.innerWidth, H = window.innerHeight, EPS = 0.5;
  const faults = [];
  const doc = document.documentElement;
  if (doc.scrollWidth > W) faults.push(`the document scrolls sideways: ${doc.scrollWidth} px wide, the window ${W} px`);
  if (doc.scrollHeight > H) faults.push(`the document scrolls: ${doc.scrollHeight} px high, the window ${H} px`);

  const px = (n) => Math.round(n * 10) / 10;
  const text = (s) => (s || "").replace(/\s+/g, " ").trim();
  function describe(el) {
    const role = el.getAttribute("role") || el.tagName.toLowerCase();
    const by = el.getAttribute("aria-labelledby");
    const labelled = by ? by.split(/\s+/).map((id) => document.getElementById(id)?.innerText ?? "").join(" ") : "";
    const name = text(el.getAttribute("aria-label")) || text(labelled) || text(el.innerText) || text(el.value)
      || text(el.getAttribute("placeholder")) || text(el.getAttribute("title"));
    return `${role} "${name.slice(0, 40)}"`;
  }
  function tag(el) {
    const cls = typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/)[0] : "";
    return el.tagName.toLowerCase() + cls;
  }

  // The padding box of an ancestor, in window coordinates (CSS zoom on the root scales the rectangle, not
  // clientLeft/clientWidth, hence the ratio).
  function clipBox(a) {
    const r = a.getBoundingClientRect();
    const zx = a.offsetWidth ? r.width / a.offsetWidth : 1, zy = a.offsetHeight ? r.height / a.offsetHeight : 1;
    const l = r.left + a.clientLeft * zx, t = r.top + a.clientTop * zy;
    return { l, t, r: l + a.clientWidth * zx, b: t + a.clientHeight * zy };
  }

  const SEL = "button, a[href], input, select, textarea, [role=menu], [role=menuitem], [role=tab], [role=dialog]";
  for (const el of document.querySelectorAll(SEL)) {
    if (!el.checkVisibility({ visibilityProperty: true })) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    const box = { l: rect.left, t: rect.top, r: rect.right, b: rect.bottom };
    const cutters = [];
    // Walk the ancestors that can clip it: a fixed element escapes them all; an absolute one skips static ones.
    let pos = getComputedStyle(el).position, a = el;
    while (pos !== "fixed") {
      let p = a.parentElement;
      if (pos === "absolute") while (p && p !== doc && getComputedStyle(p).position === "static") p = p.parentElement;
      if (!p || p === doc || p === document.body) break;  // their overflow belongs to the window, checked above
      const cs = getComputedStyle(p);
      const c = (cs.overflowX !== "visible" || cs.overflowY !== "visible") ? clipBox(p) : null;
      for (const [axis, ov] of [["x", cs.overflowX], ["y", cs.overflowY]]) {
        if (ov === "visible") continue;
        const [lo, hi] = axis === "x" ? ["l", "r"] : ["t", "b"];
        if (ov === "auto" || ov === "scroll") {  // a scrolling ancestor may hide it: keep only what shows
          box[lo] = Math.max(box[lo], c[lo]);
          box[hi] = Math.min(box[hi], c[hi]);
        } else {
          cutters.push({ p, axis, lo: c[lo], hi: c[hi], ov });
        }
      }
      a = p;
      pos = cs.position;
    }
    if (box.r - box.l <= 0 || box.b - box.t <= 0) continue;  // scrolled out of view

    const out = Math.max(-box.l, -box.t, box.r - W, box.b - H);
    if (out > EPS) faults.push(`${describe(el)} lies outside the window by ${px(out)} px`);
    for (const k of cutters) {
      const [lo, hi] = k.axis === "x" ? ["l", "r"] : ["t", "b"];
      const cut = Math.max(k.lo - box[lo], box[hi] - k.hi);
      if (cut > EPS) faults.push(`${describe(el)} is cut off by ${tag(k.p)} (overflow ${k.ov}) by ${px(cut)} px`);
    }
  }
  return faults;
}
"""


def layout_faults(page) -> list[str]:
    """One line per fault: the document scrolls, or a visible control, menu, tab or dialog lies outside the window
    by more than 0.5 px or is cut off by a non-scrolling ancestor whose overflow is not visible."""
    return page.evaluate(_SCRIPT)
