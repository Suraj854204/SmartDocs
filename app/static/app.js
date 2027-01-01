// All invoice text is inserted with textContent / value, never as HTML.
const $ = id => document.getElementById(id);
const FIELDS = [["vendor_name","Supplier"],["vendor_tax_id","Supplier tax ID"],["invoice_number","Invoice number"],
  ["purchase_order","PO number"],["invoice_date","Invoice date (YYYY-MM-DD)"],["due_date","Due date (YYYY-MM-DD)"],
  ["currency","Currency"],["subtotal","Subtotal"],["discount","Discount"],["adjustment","Shipping / rounding"],
  ["total","Total"],["bank_account","Bank account"]];
const LABELS = { safe:"Safe to approve", review:"Needs review", blocked:"Blocked",
  approved:"Approved", rejected:"Rejected", needs_human:"Held for human", awaiting_second:"Needs 2nd approval" };
const TILES = [["all","All"],["safe","Safe"],["review","Review"],["blocked","Blocked"]];
let list = [], current = null, filter = "all";

function el(tag, props = {}, ...kids) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids.filter(Boolean));
  return node;
}
const badge = r => ["approved","rejected","needs_human","awaiting_second"].includes(r.status) ? r.status : r.verdict;

function toast(text, bad) {
  const t = $("toast"); t.textContent = text; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.className = "", 4500);
}

async function api(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Request failed.");
  return body;
}
const send = (url, method, data) => api(url, { method, headers:{ "Content-Type":"application/json" }, body:JSON.stringify(data) });

async function refresh() { list = await api("api/invoices"); renderQueue(); }

function renderQueue() {
  const open = r => !["approved","rejected"].includes(r.status);
  $("tiles").replaceChildren(...TILES.map(([key, label]) => el("button",
    { className:"tile" + (filter === key ? " on" : ""), onclick:() => { filter = key; renderQueue(); } },
    el("b", { textContent:key === "all" ? list.length : list.filter(r => open(r) && r.verdict === key).length }), label)));
  const query = $("search").value.toLowerCase();
  const rows = list.filter(r => (filter === "all" || (open(r) && r.verdict === filter)) &&
    `${r.data.vendor_name} ${r.data.invoice_number} ${r.filename}`.toLowerCase().includes(query));
  // Unfinished work first, most urgent due date at the top.
  const urgency = r => open(r) ? (r.days_to_due ?? 100000) : 200000;
  rows.sort((a, b) => urgency(a) - urgency(b) || b.id - a.id);
  $("queue").replaceChildren(...rows.map(r => el("li", {}, el("button",
    { className:current && current.id === r.id ? "on" : "", onclick:() => open_(r.id) },
    el("strong", { textContent:r.data.vendor_name || r.filename }),
    el("span", { className:"pill " + badge(r), textContent:LABELS[badge(r)] }),
    el("span", { className:"sub", textContent:`#${r.id} · ${r.data.invoice_number || "no number"}` }),
    el("span", { className:"sub", textContent:`${r.data.currency || ""} ${r.data.total || ""}` }),
    open(r) && r.days_to_due !== null ? el("span", { className:"sub" + (r.days_to_due < 0 ? " late" : ""),
      textContent:r.days_to_due < 0 ? `Overdue ${-r.days_to_due} day(s)` : `Due in ${r.days_to_due} day(s)` }) : null))));
}

async function open_(id) { current = await api(`api/invoices/${id}`); renderQueue(); renderDetail(); }

function actor() {
  const name = $("actor").value.trim();
  if (!name) { toast("Enter your name at the top first.", true); $("actor").focus(); }
  return name;
}

function renderDetail() {
  const r = current, data = r.data, locked = ["approved","rejected"].includes(r.status);
  const flagged = new Set(r.issues.map(i => i.field).filter(Boolean));
  const head = locked ? `${LABELS[r.status]} (locked)` : LABELS[r.verdict];
  const hint = locked ? "Decision recorded in the history below."
    : r.verdict === "safe" ? "All automatic checks passed. Still compare the total with the document."
    : r.verdict === "blocked" ? "Do not pay this. Reject it or hand it to a supervisor."
    : `${r.issues.length} item(s) to check against the document.`;

  const inputs = {};
  const fields = FIELDS.map(([key, label]) => {
    inputs[key] = el("input", { value:data[key] ?? "", disabled:locked });
    const conf = (data.confidence || {})[key];
    return el("label", { className:"field" + (flagged.has(key) ? " flag" : "") },
      el("span", {}, label, conf === "low" ? el("em", { textContent:"low confidence" }) : null), inputs[key]);
  });
  inputs.document_type = el("select", { disabled:locked },
    ...["", "invoice","credit_note","statement","delivery_note","other"].map(v =>
      el("option", { value:v, textContent:v.replace("_"," ") || "not set" })));
  inputs.document_type.value = data.document_type || "";
  fields.unshift(el("label", { className:"field" }, el("span", { textContent:"Document type" }), inputs.document_type));

  const grid = (rows, columns, prefix) => {
    const made = [];
    const body = el("tbody");
    const add = (row = {}) => {
      const cells = columns.map(([key]) => el("input", { value:row[key] ?? "", disabled:locked, ariaLabel:key,
        className:prefix && flagged.has(`${prefix}.${made.length + 1}`) ? "flag" : "" }));
      made.push(cells);
      body.append(el("tr", {}, ...cells.map(c => el("td", {}, c))));
    };
    rows.forEach(add);
    const read = () => made.map(cells => Object.fromEntries(columns.map(([k], i) => [k, cells[i].value.trim() || null])))
      .filter(row => Object.values(row).some(Boolean));
    const table = el("table", {}, el("thead", {}, el("tr", {}, ...columns.map(([, l]) => el("th", { textContent:l })))), body);
    return { node:el("div", { className:"scroll" }, table,
      locked ? null : el("button", { className:"link", textContent:"+ Add row", onclick:() => add() })), read };
  };
  const lines = grid(data.line_items || [], [["description","Description"],["quantity","Qty"],["unit_price","Unit price"],["amount","Amount"]], "line_items");
  const taxes = grid(data.taxes || [], [["label","Tax"],["amount","Amount"]]);

  async function save() {
    const name = actor(); if (!name) return;
    const changes = { line_items:lines.read(), taxes:taxes.read() };
    Object.entries(inputs).forEach(([k, input]) => changes[k] = input.value.trim() || null);
    await act(() => send(`api/invoices/${r.id}`, "PATCH", { version:r.version, actor:name, changes }), "Saved. Checks re-run.");
  }

  async function reread(event) {
    const name = actor(); if (!name) return;
    const button = event.target;
    button.disabled = true; button.textContent = "Reading…";
    await act(() => send(`api/invoices/${r.id}/reread`, "POST", { version:r.version, actor:name }), "Read finished.");
    button.disabled = false; button.textContent = "Read again with AI";
  }

  const note = el("textarea", { rows:2, placeholder:"What did you check, or why hold / reject?" });
  const ack = el("input", { type:"checkbox" });
  const decide = (action, done) => async () => {
    const name = actor(); if (!name) return;
    await act(() => send(`api/invoices/${r.id}/decision`, "POST",
      { version:r.version, actor:name, action, note:note.value, acknowledged:ack.checked }), done);
  };

  const original = `api/invoices/${r.id}/file`;
  const s = r.supplier, places = data.currency === "JPY" ? 0 : 2;
  const cash = minor => `${data.currency} ${(minor / 10 ** places).toFixed(places)}`;  // display only
  const history = s.approved_count
    ? `${s.approved_count} approved, ${cash(s.total_minor)} in all. Usual amount ${cash(s.typical_minor)}. Last dated ${s.last_invoice_date || "unknown"}.`
    : "No approved invoices from this supplier in this currency yet.";
  const second = r.status === "awaiting_second";
  $("detail").replaceChildren(
    el("div", { className:"banner " + (locked ? r.status : r.verdict) }, el("h2", { textContent:head }), el("div", { textContent:hint })),
    el("div", { className:"split" },
      el("div", { className:"card doc" }, el("h3", { textContent:r.filename }),
        r.mime === "application/pdf" ? el("iframe", { src:original, title:"Original invoice" })
          : el("img", { src:original, alt:"Original invoice" }),
        el("a", { href:original, target:"_blank", textContent:"Open original in new tab" })),
      el("div", {},
        r.issues.length ? el("div", { className:"card" }, el("h3", { textContent:"Why" }),
          el("ul", { className:"issues" }, ...r.issues.map(i => el("li", { className:i.severity }, i.message,
            i.match_id ? el("button", { className:"link", textContent:"Open match", onclick:() => open_(i.match_id) }) : null)))) : null,
        !locked && r.extract_error ? el("div", { className:"card" }, el("h3", { textContent:"AI reading failed" }),
          el("p", { textContent:"Fix the cause shown above, then read the same file again. No need to upload it twice." }),
          el("button", { textContent:"Read again with AI", onclick:reread })) : null,
        el("div", { className:"card" }, el("h3", { textContent:"Supplier history" }), el("div", { textContent:history })),
        el("div", { className:"card" }, el("h3", { textContent:"Extracted fields" }), locked ? null : el("p", { textContent:"Correct only what the AI misread. If the supplier printed a wrong figure, hold or reject." }), el("div", { className:"fields" }, ...fields)),
        el("div", { className:"card" }, el("h3", { textContent:"Line items" }), lines.node),
        el("div", { className:"card" }, el("h3", { textContent:"Taxes" }), taxes.node,
          locked ? null : el("div", { className:"actions" }, el("button", { textContent:"Save corrections", onclick:save }))),
        locked ? null : el("div", { className:"card" }, el("h3", { textContent:"Decision" }),
          second ? el("p", { textContent:`First approval by ${r.first_approver}. A different person must confirm.` })
            : r.two_person ? el("p", { textContent:`Two different people must approve: ${r.two_person_reasons.join(", ")}.` }) : null,
          note,
          r.verdict === "review" ? el("label", { className:"check" }, ack, "I checked every flagged item against the document") : null,
          el("div", { className:"actions" },
            el("button", { textContent:second ? "Give second approval" : r.two_person ? "Give first approval" : "Approve", disabled:r.verdict === "blocked", onclick:decide("approve", r.two_person && !second ? "First approval recorded." : "Approved.") }),
            el("button", { className:"warn", textContent:"Needs human review", onclick:decide("needs_human","Held for review.") }),
            el("button", { className:"danger", textContent:"Reject", onclick:decide("reject","Rejected.") }))),
        el("div", { className:"card" }, el("h3", { textContent:"History" }), el("ul", { className:"log" },
          ...r.events.map(e => el("li", { textContent:`${new Date(e.at).toLocaleString()} · ${e.actor} · ${e.action.replace("_"," ")} · ${e.detail}` })))))));
}

async function act(request, done) {
  try { current = await request(); toast(done); await refresh(); renderDetail(); }
  catch (error) { toast(error.message, true); }
}

async function upload(files) {
  const busy = $("busy");
  for (const [index, file] of files.entries()) {
    busy.hidden = false;
    busy.textContent = `Reading ${file.name} (${index + 1} of ${files.length}). This can take up to a minute or two.`;
    const form = new FormData(); form.append("file", file);
    try {
      current = await api("api/invoices", { method:"POST", body:form }); await refresh(); renderDetail();
      if (current.extract_error) toast(`${file.name} saved, but not read: ${current.extract_error}`, true);
      else toast(`${file.name} read.`);
    }
    catch (error) { toast(`${file.name}: ${error.message}`, true); }
  }
  busy.hidden = true;
  $("file").value = "";
}

function showAi(text, state) { $("ai").textContent = text; $("ai").className = "ai " + state; }
$("ai").onclick = async () => {
  showAi("Testing Gemini…", "");
  try {
    const result = await api("api/ai/test", { method:"POST" });
    showAi(result.ok ? "Gemini working" : "Gemini not working", result.ok ? "ok" : "bad");
    toast(result.message, !result.ok);
  } catch (error) { showAi("Gemini not working", "bad"); toast(error.message, true); }
};
api("api/ai").then(ai => showAi(ai.configured ? "Test Gemini" : "Gemini key missing", ai.configured ? "" : "bad"))
  .catch(() => showAi("AI status unknown", "bad"));

$("file").onchange = e => upload([...e.target.files]);
$("drop").ondragover = e => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = e => { e.preventDefault(); $("drop").classList.remove("over"); upload([...e.dataTransfer.files]); };
$("search").oninput = renderQueue;
try { $("actor").value = localStorage.getItem("clerk") || ""; } catch {}
$("actor").onchange = e => { try { localStorage.setItem("clerk", e.target.value); } catch {} };
refresh().catch(error => toast(error.message, true));
