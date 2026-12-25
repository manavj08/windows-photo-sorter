const $ = id => document.getElementById(id);
const PAGE = 100;
let sources = [], page = 0, total = 0, timer = null, summary = null, lastJob = null;

const api = async (path, body) => {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Something went wrong");
  return j;
};
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = n => Number(n).toLocaleString();
const size = b => b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB";
const toast = m => { const t = $("toast"); t.textContent = m; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 5000); };
const setTheme = t => { document.documentElement.dataset.theme = t; $("theme").textContent = t === "dark" ? "Light" : "Dark"; try { localStorage.setItem("theme", t); } catch (e) {} };
let saved = "light"; try { saved = localStorage.getItem("theme") || saved; } catch (e) {}
setTheme(saved);
$("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

/* ---------- what to scan ---------- */
function drawSources() {
  $("srcs").replaceChildren(...sources.map((s, i) => {
    const li = document.createElement("li");
    li.innerHTML = `<span>${esc(s)}</span><button aria-label="Remove ${esc(s)}">×</button>`;
    li.querySelector("button").onclick = () => { sources.splice(i, 1); drawSources(); };
    return li;
  }));
}
const addSource = p => { p = (p || "").trim(); if (p && !sources.includes(p)) { sources.push(p); drawSources(); } };
$("add").onclick = () => { addSource($("srcIn").value); $("srcIn").value = ""; };
$("srcIn").onkeydown = e => { if (e.key === "Enter") $("add").click(); };
async function browse(prompt) { try { return (await api("/api/pick", { prompt })).path; } catch (e) { toast(e.message); } }
$("pickSrc").onclick = async () => addSource(await browse("Choose a folder to scan"));
$("pickDst").onclick = async () => { const p = await browse("Choose where organized files should go"); if (p) $("dst").value = p; };
api("/api/org/drives").then(ds => $("drives").replaceChildren(...ds.map(d => {
  const b = document.createElement("button"); b.className = "mx-btn small";
  b.textContent = d.total ? `${d.path}  (${d.kind}, ${size(d.free)} free)` : d.path;
  b.onclick = () => addSource(d.path); return b;
}))).catch(() => {});

/* ---------- scan, pause, stop ---------- */
$("scan").onclick = async () => {
  if (!sources.length && $("srcIn").value.trim()) $("add").click();
  if (!sources.length) return toast("Add a folder or drive first.");
  try {
    await api("/api/org/scan", { sources, dest: $("dst").value.trim(), min_kb: +$("minkb").value || 0, photos: $("photos").checked, videos: $("videos").checked });
    watch();
  } catch (e) { toast(e.message); }
};
$("pause").onclick = async () => { await api("/api/org/pause", { paused: $("pause").textContent === "Pause" }); poll(); };
$("stop").onclick = async () => { await api("/api/org/stop", {}); };
const LABEL = { hashing: "Comparing", "reading text": "Reading text of", "comparing text": "Comparing text of", finding: "Finding files", reading: "Reading", moving: "Moving", restoring: "Restoring", starting: "Starting", done: "Finishing" };

function watch() { clearInterval(timer); poll(); timer = setInterval(poll, 700); }
async function poll() {
  const st = await api("/api/org/state"), j = st.job;
  const busy = j.running;
  ["scan", "undo", "apply", "dupFind"].forEach(id => $(id).disabled = busy);
  $("pause").hidden = $("stop").hidden = !busy;
  $("pause").textContent = j.paused ? "Resume" : "Pause";
  $("barBox").hidden = !busy;
  if (busy) {
    $("status").textContent = j.paused ? "Paused" : `${LABEL[j.phase] || j.phase} ${fmt(j.done)}${j.total ? " of " + fmt(j.total) : " files so far"}…`;
    $("bar").style.width = j.total ? (100 * j.done / j.total) + "%" : "8%";
    return;
  }
  clearInterval(timer); timer = null; $("status").textContent = "";
  if (lastJob !== j.kind + j.result + j.error || !summary) {
    const finished = j.kind && (j.result || j.error);
    lastJob = j.kind + j.result + j.error;
    if (finished && j.error) toast(j.error);
    else if (finished && j.kind === "scan" && !j.result?.partial) { toast("List ready. Looking for duplicates…"); api("/api/org/dups/find", {}).then(watch).catch(e => toast(e.message)); }
    else if (finished && j.kind === "scan") toast(j.result?.partial ? "Stopped early: this list covers the files read so far. Nothing has been changed." : "List ready. Nothing has been changed yet.");
    else if (finished && j.kind === "apply") toast(`Moved ${fmt(j.result.moved)} file(s)` + (j.result.stopped ? " (stopped early)" : "") + (j.result.error_count ? `, ${j.result.error_count} could not be moved: ${j.result.errors[0].error}` : ""));
    else if (finished && j.kind === "dups") toast(j.result.sets ? `${fmt(j.result.sets)} set(s) of copies found, ${size(j.result.extra_bytes)} could be freed.` : "No exact copies found.");
    else if (finished && j.kind === "undo") toast(`Restored ${fmt(j.result.restored)} file(s)` + (j.result.skipped_count ? `, ${j.result.skipped_count} left (changed since)` : ""));
  }
  await refresh(st);
}

/* ---------- review ---------- */
function drawCards(st) {
  const kb = [["Files found", st.found], ["Read", st.scanned], ["Ticked to move", st.approved], ["Size to move", size(st.approved_bytes)], ["Need review", st.by_conf?.low || 0]];
  $("cards").replaceChildren(...kb.map(([k, v]) => { const d = document.createElement("div"); d.className = "c"; d.innerHTML = `<b>${typeof v === "number" ? fmt(v) : v}</b><span>${k}</span>`; return d; }));
  $("warnVol").hidden = !st.cross_volume;
  const sel = $("fType"), cur = sel.value;
  sel.innerHTML = `<option value="">All types</option>` + Object.entries(st.by_type || {}).sort((a, b) => b[1] - a[1]).map(([t, n]) => `<option value="${esc(t)}">${esc(t)} (${fmt(n)})</option>`).join("");
  sel.value = cur;
  const s = st.skipped || {}, x = st.stats || {};
  $("skipBox").innerHTML = `<b>Left alone, on purpose</b><ul>
    <li>${fmt(x.app_folders || 0)} program folders and ${fmt(x.project_folders || 0)} code-project folders (moving files out could break them)</li>
    <li>${fmt(x.code_files || 0)} code and web files (.py, .html, .js ...), left where they are</li>
    <li>${fmt(x.cloud_only || 0)} OneDrive files that are not downloaded to this PC</li>
    <li>${fmt(x.small || 0)} images under the size limit, ${fmt(s.tiny || 0)} tiny images</li>
    <li>${fmt(s.photos_off || 0)} photos left out because that option was off</li>
    <li>${fmt(s.unreadable || 0)} files that could not be read (they go to review)</li>
    <li>${fmt(x.denied || 0)} folders or files Windows would not let this app open</li></ul>`
    + (st.denied?.length ? `<p class="mx-sub">First few: ${st.denied.map(esc).join("; ")}</p>` : "")
    + (st.plan_ocr === false ? `<p class="mx-sub">OCR (Tesseract) is not installed, so scanned PDFs and images could not be read.</p>` : "");
}

async function refresh(st) {
  summary = st = st || await api("/api/org/state");
  $("warnPkg").hidden = !st.missing?.length;
  if (st.missing?.length) $("warnPkg").innerHTML = `This app is running with a Python that is missing: <b>${st.missing.map(esc).join(", ")}</b>, so those files can't be read and land in _Review. Close this window, run <b>setup.bat</b>, then <b>start.bat organizer</b> (it uses the right Python). Running now: ${esc(st.python)}`;
  $("undo").hidden = !st.can_undo;
  if (st.can_undo) $("undo").textContent = `Undo last run (${fmt(st.undo_count)} files)`;
  $("review").hidden = !st.plan || !st.items && !st.found;
  if (st.plan && !sources.length && st.sources) { sources = [...st.sources]; drawSources(); $("dst").value = st.dest; }
  $("empty").hidden = !(st.plan && !st.items);
  $("empty").textContent = "Nothing to organize was found in those folders.";
  if (st.plan) { drawCards(st); await loadPage(); }
}

const filters = () => ({ type: $("fType").value, confidence: $("fConf").value, approved: $("fAppr").value, q: $("fQ").value.trim() });
async function loadPage() {
  const f = filters(), qs = new URLSearchParams({ ...f, offset: page * PAGE, limit: PAGE });
  const r = await api("/api/org/items?" + qs);
  total = r.total;
  if (page && page * PAGE >= total) { page = Math.max(0, Math.ceil(total / PAGE) - 1); return loadPage(); }
  $("pageInfo").textContent = total ? `${fmt(page * PAGE + 1)}–${fmt(Math.min(total, (page + 1) * PAGE))} of ${fmt(total)}` : "No files match";
  $("prev").disabled = page === 0; $("next").disabled = (page + 1) * PAGE >= total;
  $("rows").replaceChildren(...r.items.map(row));
}
function row(it) {
  const tr = document.createElement("tr");
  tr.className = it.approved ? "" : "off";
  tr.innerHTML = `<td><input type="checkbox" aria-label="Approve ${esc(it.old_name)}" ${it.approved ? "checked" : ""}></td>
    <td class="old"><button class="mx-btn ghost small" data-reveal title="Show in file manager">${esc(it.old_name)}</button><small>${esc(it.src)}</small></td>
    <td><input type="text" data-f="name" value="${esc(it.new_name)}" aria-label="New name"></td>
    <td><input type="text" data-f="folder" value="${esc(it.folder)}" aria-label="Folder"></td>
    <td><span class="tag ${it.confidence}">${it.confidence}</span><small class="mx-sub"> ${esc(it.type)}: ${esc(it.reason)}</small></td>`;
  tr.querySelector("input[type=checkbox]").onchange = async e => { tr.className = e.target.checked ? "" : "off"; await api("/api/org/set", { approved: e.target.checked, ids: [it.id] }); };
  tr.querySelectorAll("input[type=text]").forEach(inp => inp.onchange = async () => {
    try { await api("/api/org/edit", { id: it.id, [inp.dataset.f]: inp.value }); } catch (e) { toast(e.message); loadPage(); }
  });
  tr.querySelector("[data-reveal]").onclick = () => api("/api/org/reveal", { id: it.id }).catch(e => toast(e.message));
  return tr;
}
["fType", "fConf", "fAppr"].forEach(id => $(id).onchange = () => { page = 0; loadPage(); });
let qt; $("fQ").oninput = () => { clearTimeout(qt); qt = setTimeout(() => { page = 0; loadPage(); }, 300); };
$("prev").onclick = () => { page--; loadPage(); };
$("next").onclick = () => { page++; loadPage(); };
const bulk = async v => { const r = await api("/api/org/set", { approved: v, filter: filters() }); toast(`${fmt(r.changed)} file(s) ${v ? "ticked" : "unticked"}`); await refresh(); };
$("all").onclick = () => bulk(true);
$("none").onclick = () => bulk(false);
$("csv").onclick = () => api("/api/org/export", {}).catch(e => toast(e.message));

$("apply").onclick = async () => {
  if (!summary?.approved) return toast("Tick at least one file.");
  if (!confirm(`Move and rename ${fmt(summary.approved)} file(s) (${size(summary.approved_bytes)}) into:\n${summary.dest}\n\nYou can pause, stop, or undo afterwards.`)) return;
  try { await api("/api/org/apply", {}); watch(); } catch (e) { toast(e.message); }
};
$("undo").onclick = async () => {
  if (!confirm("Put the files from the last run back where they were?")) return;
  try { await api("/api/org/undo", {}); watch(); } catch (e) { toast(e.message); }
};

/* ---------- tabs ---------- */
function tab(name) {
  [["List", "paneList"], ["Dups", "paneDups"], ["Large", "paneLarge"], ["Skip", "paneSkip"]].forEach(([n, pane]) => { $("tab" + n).setAttribute("aria-pressed", n === name); $(pane).hidden = n !== name; });
  if (name === "Dups") loadDups();
  if (name === "Large") api("/api/org/large").then(rows => $("largeRows").replaceChildren(...rows.map(r => {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${size(r.bytes)}</td><td>${esc(r.ext || "file")}</td><td class="old">${esc(r.path)}</td><td><button class="mx-btn small">Show</button></td>`;
    tr.querySelector("button").onclick = () => api("/api/org/reveal-path", { path: r.path }).catch(e => toast(e.message));
    return tr;
  })));
}
$("tabDups").onclick = () => tab("Dups");
$("tabList").onclick = () => tab("List"); $("tabLarge").onclick = () => tab("Large"); $("tabSkip").onclick = () => tab("Skip");

/* ---------- duplicates ---------- */
const DPAGE = 20;
let dpage = 0;
$("dupFind").onclick = async () => { try { await api("/api/org/dups/find", {}); watch(); } catch (e) { toast(e.message); } };
$("dupPrev").onclick = () => { dpage--; loadDups(); };
$("dupNext").onclick = () => { dpage++; loadDups(); };
async function dupCall(path, body) {
  try { return await api(path, body); } catch (e) { toast(e.message); return null; }
}
function warnText(onedrive, what) {
  return `${what}\n\nIt goes to the Recycle Bin, so you can restore it.` + (onedrive ? "\n\nWARNING: this file is in OneDrive. Deleting it also removes it from your other devices and the OneDrive website." : "");
}
async function delOne(g, m) {
  if (m.id === g.keeper) return toast("That is the copy being kept.");
  if (!confirm(warnText(m.onedrive, `Delete this copy?\n${m.src}`))) return;
  const r = await dupCall("/api/org/dups/delete", { gid: g.gid, id: m.id, ack_onedrive: m.onedrive });
  if (r) { toast(`Deleted. ${size(r.bytes)} freed.`); await refresh(); await loadDups(); }
}
async function delAll(g) {
  const extra = g.members.filter(m => m.id !== g.keeper), od = extra.some(m => m.onedrive);
  if (!confirm(warnText(od, `Delete ${extra.length} extra cop${extra.length === 1 ? "y" : "ies"} and keep:\n${g.members.find(m => m.id === g.keeper).src}`))) return;
  const r = await dupCall("/api/org/dups/delete-extras", { gid: g.gid, ack_onedrive: od });
  if (r) { toast(`Deleted ${fmt(r.deleted)} file(s), ${size(r.bytes)} freed.`); await refresh(); await loadDups(); }
}
function dupGroup(g) {
  const d = document.createElement("div");
  d.className = "dg";
  d.innerHTML = `<div class="dgh"><b>${esc(g.members[0].name)}</b><span class="mx-sub">${g.kind === "near" ? `<b>Near copies, ${Math.round(g.similarity * 100)}% same text.</b> Check before deleting. ` : ""}${g.members.length} copies, ${size(g.bytes)} each, ${size(g.bytes * (g.members.length - 1))} to free</span><span class="spacer"></span><button class="mx-btn small" data-all>Delete all extra copies</button></div>`;
  d.querySelector("[data-all]").onclick = () => delAll(g);
  g.members.forEach(m => {
    const keep = m.id === g.keeper, r = document.createElement("div");
    r.className = "dgm" + (keep ? " keep" : "") + (m.exists ? "" : " gone"); r.tabIndex = 0;
    r.innerHTML = `<span class="tag ${keep ? "high" : "medium"}">${keep ? "Keeping" : "Copy"}</span><span class="old">${esc(m.src)}${m.onedrive ? ' <b class="od">OneDrive</b>' : ""}${m.exists ? "" : " (missing)"}</span>
      <button class="mx-btn small" data-open>Open location</button>${keep ? "" : '<button class="mx-btn small" data-keep>Keep this one instead</button><button class="mx-btn small danger" data-del>Delete</button>'}`;
    r.querySelector("[data-open]").onclick = () => api("/api/org/dups/reveal", { id: m.id }).catch(e => toast(e.message));
    r.querySelector("[data-keep]")?.addEventListener("click", async () => { try { await api("/api/org/dups/keeper", { gid: g.gid, id: m.id }); await loadDups(); } catch (e) { toast(e.message); } });
    r.querySelector("[data-del]")?.addEventListener("click", () => delOne(g, m));
    r.onkeydown = e => { if (e.key === "Delete" && !keep && !/INPUT|SELECT/.test(e.target.tagName)) { e.preventDefault(); delOne(g, m); } };
    d.append(r);
  });
  return d;
}
async function loadDups() {
  const r = await api(`/api/org/dups?offset=${dpage * DPAGE}&limit=${DPAGE}`);
  if (dpage && dpage * DPAGE >= r.total) { dpage = Math.max(0, Math.ceil(r.total / DPAGE) - 1); return loadDups(); }
  $("dupInfo").textContent = !r.checked ? "Finds exact copies, and documents whose text is almost the same. Nothing is deleted until you press Delete."
    : r.total ? `${fmt(r.total)} set(s) of copies, ${fmt(r.extra_files)} extra file(s), ${size(r.extra_bytes)} could be freed. Only the kept copy is moved into the sorted folders. Select a copy and press Del to delete it.`
    : "No exact copies found.";
  $("dupList").replaceChildren(...r.groups.map(dupGroup));
  $("dupPage").textContent = r.total > DPAGE ? `${dpage * DPAGE + 1}–${Math.min(r.total, (dpage + 1) * DPAGE)} of ${r.total}` : "";
  $("dupPrev").hidden = $("dupNext").hidden = r.total <= DPAGE;
  $("dupPrev").disabled = dpage === 0; $("dupNext").disabled = (dpage + 1) * DPAGE >= r.total;
}

poll().catch(e => toast(e.message));
