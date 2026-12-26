// Reads an application form: its questions, buttons and notices. Changes nothing except adding data-jh ids,
// which selfapply.py uses to find the same element again (the random start keeps ids of different pages apart). Looks inside open shadow roots too.
frameNo => {
  const clean = t => (t || "").replace(/\s+/g, " ").trim();
  const up = e => e.parentElement || (e.getRootNode() instanceof ShadowRoot ? e.getRootNode().host : null);
  const all = [];
  (function walk(root) {
    for (const e of root.querySelectorAll("*")) { all.push(e); if (e.shadowRoot) walk(e.shadowRoot); }
  })(document);
  const tag = e => {
    if (!e.hasAttribute("data-jh")) { window.__jhNext = (window.__jhNext || Math.floor(Math.random() * 1e6) * 1000) + 1; e.setAttribute("data-jh", "f" + frameNo + "x" + window.__jhNext); }
    return e.getAttribute("data-jh");
  };
  const shown = e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.display !== "none" && r.right > 0 && r.bottom + window.scrollY > 0;
  };
  const near = (e, n) => { for (let p = e, i = 0; p && i <= n; p = up(p), i++) if (shown(p)) return true; return false; };
  const role = e => (e.getAttribute("role") || "").toLowerCase();
  const typeOf = e => (e.getAttribute("type") || "text").toLowerCase();
  const isBox = e => (e.tagName === "INPUT" && ["checkbox", "radio"].includes(typeOf(e))) || (e.tagName !== "INPUT" && ["checkbox", "radio"].includes(role(e)));
  const boxKind = e => e.tagName === "INPUT" ? typeOf(e) : role(e);
  const isCombo = e => role(e) === "combobox" || (e.tagName === "BUTTON" && e.getAttribute("aria-haspopup") === "listbox")
    || (e.tagName === "INPUT" && ["list", "both"].includes(e.getAttribute("aria-autocomplete")));
  const usable = e => {
    if (e.disabled || e.getAttribute("aria-disabled") === "true" || e.readOnly && !isCombo(e)) return false;
    if (e.tagName === "INPUT" && ["hidden", "submit", "button", "search", "image", "reset"].includes(typeOf(e))) return false;
    if (e.tagName === "INPUT" && typeOf(e) === "file") return near(e, 5);
    if (isBox(e) && !shown(e) && [...(up(e)?.children || [])].filter(b => b.tagName === "BUTTON" && /^(yes|no)$/i.test(clean(b.innerText))).length === 2) return false;
    if (isBox(e)) return near(e, 2);
    return shown(e) && e.getAttribute("aria-hidden") !== "true";
  };
  const controls = all.filter(e => (["INPUT", "TEXTAREA", "SELECT"].includes(e.tagName) || isBox(e) || isCombo(e)) && usable(e));
  const contains = (p, e) => { for (let x = e; x; x = up(x)) if (x === p) return true; return false; };
  const inside = p => controls.filter(c => contains(p, c));
  const byIds = (e, ids) => clean((ids || "").split(/\s+/).map(id => { const n = e.getRootNode().getElementById?.(id); return n ? n.innerText : ""; }).join(" "));
  const GENERIC = /^(attach|upload|choose|browse|select|drag|drop|add)\b.{0,40}$/i;
  // Text around a control (or a group of controls), climbing until a parent also holds other questions.
  function around(e, group, drop) {
    for (let p = up(e), i = 0; p && i < 9 && p !== document.body; p = up(p), i++) {
      if (inside(p).some(c => !group.includes(c))) return "";
      const attr = clean(p.getAttribute("label") || (typeof p.label === "string" ? p.label : ""));
      if (attr) return attr;
      const lines = (p.innerText || "").split("\n").map(clean).filter(t => t && !drop.includes(t) && !GENERIC.test(t) && !/^[*✱]$/.test(t));
      if (lines.length) return lines.slice(0, 2).join(" ");
    }
    return "";
  }
  function labelOf(e) {
    const parts = [e.labels && e.labels.length ? clean([...e.labels].map(l => l.innerText).join(" ")) : "",
      byIds(e, e.getAttribute("aria-labelledby")), clean(e.getAttribute("aria-label"))].filter(t => t && !GENERIC.test(t));
    if (typeOf(e) === "file" && e.tagName === "INPUT") {
      for (let p = up(e), i = 0; p && i < 6; p = up(p), i++) if (role(p) === "group" && p.getAttribute("aria-labelledby")) return byIds(p, p.getAttribute("aria-labelledby"));
    }
    return parts[0] || around(e, [e], [clean(e.innerText)]) || clean(e.getAttribute("placeholder")) || clean(e.name);
  }
  const star = /\s*[*✱]\s*/g;
  // The small print of one question, one paragraph per line. Section headings such as "[ Consent ]" belong to the next question.
  function helpOf(e, group) {
    const mine = (e.getAttribute("aria-describedby") || "").split(/\s+/).filter(id => /desc|help|hint/i.test(id)).map(id => e.getRootNode().getElementById?.(id)).filter(Boolean);
    let from = mine[0];
    for (let p = up(e), i = 0; !from && p && i < 9 && p !== document.body && !inside(p).some(c => !group.includes(c)); p = up(p), i++)
      from = [...p.querySelectorAll("[class*=description],[id$=description],[class*=help-text],[class*=helper]")].find(n => shown(n) && !contains(n, e));
    return (from?.innerText || "").split("\n").map(clean).filter(t => t && !/^\[.*\]$/.test(t)).join("\n").slice(0, 5000);
  }
  const errorOf = e => clean(byIds(e, e.getAttribute("aria-errormessage"))) || (e.getAttribute("aria-invalid") === "true" ? "needs attention" : "");
  const base = (e, label, group) => ({id: tag(e), label: clean(label.replace(star, " ")).slice(0, 400), help: helpOf(e, group || [e]),
    required: !!(e.required || e.getAttribute("aria-required") === "true" || /[*✱]/.test(label)),
    desc: clean([e.name, e.id, e.getAttribute("autocomplete"), e.getAttribute("placeholder")].filter(Boolean).join(" ")).toLowerCase(),
    invalid: !!(e.matches(":invalid") || e.getAttribute("aria-invalid") === "true"), error: errorOf(e)});
  const linksIn = e => [...(e?.querySelectorAll?.("a[href]") || [])].map(a => ({text: clean(a.innerText).slice(0, 80), url: a.href}));
  const fields = [], done = new Set();
  for (const e of controls) {
    if (done.has(e)) continue;
    if (isBox(e) && boxKind(e) === "radio") {
      let holder = e.tagName === "INPUT" ? null : up(e);
      while (holder && role(holder) !== "radiogroup") holder = up(holder);
      const group = controls.filter(c => isBox(c) && boxKind(c) === "radio" && (e.tagName === "INPUT"
        ? c.tagName === "INPUT" && c.name === e.name && c.form === e.form && (e.name || c === e) : holder ? contains(holder, c) : c === e));
      group.forEach(c => done.add(c));
      const options = group.map(c => ({id: tag(c), text: labelOf(c) || clean(c.value)}));
      let box = up(e); while (box && !(role(box) === "radiogroup" || box.tagName === "FIELDSET")) box = up(box);
      const legend = box && group.every(c => contains(box, c)) && inside(box).every(c => group.includes(c))
        ? byIds(box, box.getAttribute("aria-labelledby")) || clean(box.getAttribute("aria-label")) || clean(box.querySelector("legend")?.innerText) : "";
      const label = legend || around(e, group, options.map(o => o.text)) || clean(e.name);
      const on = group.findIndex(c => c.tagName === "INPUT" ? c.checked : c.getAttribute("aria-checked") === "true");
      fields.push({...base(e, label, group), kind: "choice", options, value: on < 0 ? "" : options[on].text, required: group.some(c => c.required) || /[*✱]/.test(label)});
      continue;
    }
    done.add(e);
    const label = labelOf(e);
    if (isBox(e)) {
      let box = up(e); while (box && box.tagName !== "FIELDSET" && role(box) !== "group") box = up(box);
      const q = box ? clean(box.querySelector("legend")?.innerText) || byIds(box, box.getAttribute("aria-labelledby")) : "";
      const holder = e.labels?.[0] || up(e);
      fields.push({...base(e, label), kind: "checkbox", group: e.name || "", question: q === label ? "" : clean(q.replace(star, " ")).slice(0, 300), links: linksIn(holder),
        value: (e.tagName === "INPUT" ? e.checked : e.getAttribute("aria-checked") === "true") ? "yes" : ""});
    } else if (e.tagName === "SELECT") {
      const options = [...e.options].filter(o => !o.disabled && clean(o.text) && (o.value || !/^(select|choose|please|-)/i.test(clean(o.text))));
      fields.push({...base(e, label), kind: "select", options: options.map(o => ({id: "", text: clean(o.text)})),
        value: options.includes(e.selectedOptions[0]) ? clean(e.selectedOptions[0].text) : ""});
    } else if (e.tagName === "INPUT" && typeOf(e) === "file") {
      fields.push({...base(e, label), kind: "file", accept: e.accept || "", value: [...(e.files || [])].map(f => f.name).join(", ")});
    } else if (isCombo(e)) {
      const box = e.closest("[class*=control]"), picked = box && [...box.querySelectorAll("[class*=singleValue],[class*=single-value],[class*=multi-value__label]")].map(n => clean(n.innerText)).join(", ");
      const text = e.tagName === "INPUT" ? clean(e.value) : clean(e.innerText);
      fields.push({...base(e, label), kind: "combobox", value: picked || (/^(select|choose|please)\b/i.test(text) ? "" : text)});
    } else {
      const secret = e.tagName === "INPUT" && (typeOf(e) === "password" || /one-time-code|^cc-/.test(e.getAttribute("autocomplete") || "") ||
        (/password/.test(e.getAttribute("autocomplete") || "") && !/e-?mail/i.test(e.name + " " + label)));  // some sites mark email boxes that way to stop autofill
      fields.push({...base(e, label), kind: e.tagName === "TEXTAREA" ? "textarea" : "text", type: typeOf(e), secret,
        payment: /^cc-/.test(e.getAttribute("autocomplete") || ""), max: e.maxLength > 0 ? e.maxLength : 0, value: secret ? "" : e.value});
    }
  }
  // Yes / No questions made of two plain buttons.
  const plain = all.filter(e => e.tagName === "BUTTON" && shown(e) && !isBox(e) && !isCombo(e));
  for (const yes of plain.filter(b => /^yes$/i.test(clean(b.innerText)))) {
    const no = plain.find(b => up(b) === up(yes) && /^no$/i.test(clean(b.innerText)));
    if (!no) continue;
    const hidden = up(yes).querySelector("input[type=checkbox]"), pair = [yes, no];
    const on = pair.find(b => b.getAttribute("aria-pressed") === "true" || /(^|[\s_-])(active|selected)([\s_-]|$)/i.test(b.className));
    let label = "";
    for (let p = up(yes), i = 0; p && i < 6 && !label; p = up(p), i++) {
      if (inside(p).some(c => c !== hidden)) break;
      label = (p.innerText || "").split("\n").map(clean).filter(t => t && !/^((yes|no)+|[*✱])$/i.test(t.replace(/ /g, ""))).slice(0, 2).join(" ");
    }
    const need = hidden?.required || /[*✱]/.test(label) || !!up(yes).parentElement?.querySelector("[class*=required]");
    fields.push({id: tag(yes), label: clean(label.replace(star, " ")).slice(0, 400), required: !!need, desc: "", invalid: false, error: "", kind: "choice",
      options: pair.map(b => ({id: tag(b), text: clean(b.innerText)})), value: on ? clean(on.innerText) : "", y: 0});
  }
  const order = new Map(all.map((e, i) => [e.getAttribute("data-jh"), i]));
  fields.sort((a, b) => order.get(a.id) - order.get(b.id));
  const buttons = all.filter(e => (e.tagName === "BUTTON" || (e.tagName === "INPUT" && ["submit", "button"].includes(typeOf(e))) || role(e) === "button" || /-button$/i.test(e.tagName)) && shown(e))
    .map(e => ({e, text: clean(e.innerText || e.value || e.getAttribute("aria-label"))}))
    .filter(b => b.text && b.text.length <= 40).map(b => ({id: tag(b.e), text: b.text, disabled: !!(b.e.disabled || b.e.getAttribute("aria-disabled") === "true")}));
  const links = [], seen = new Set();
  for (const a of all) if (a.tagName === "A" && /^https?:/.test(a.href) && shown(a) && /privacy|notice|terms|policy|data protection|consent/i.test(a.innerText || "") && !seen.has(a.href)) {
    seen.add(a.href); links.push({text: clean(a.innerText).slice(0, 80), url: a.href}); }
  const alerts = [...new Set(all.filter(e => (role(e) === "alert" || /(^|[\s_-])error([\s_-]|$)/i.test(typeof e.className === "string" ? e.className : "")) && shown(e))
    .map(e => clean(e.innerText)).filter(t => t && t.length < 200))].slice(0, 12);
  const text = [document.body?.innerText || "", ...all.filter(e => e.shadowRoot).map(e => [...e.shadowRoot.children].map(c => c.innerText || "").join(" "))].join("\n").slice(0, 60000);
  return {fields, buttons, links, alerts, text};
}
