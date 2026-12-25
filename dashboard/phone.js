const $ = id => document.getElementById(id);
const api = async (path, body) => {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Something went wrong");
  return j;
};
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = n => Number(n).toLocaleString();
const size = b => b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB";
const toast = m => { const t = $("toast"); t.textContent = m; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 6000); };
const setTheme = t => { document.documentElement.dataset.theme = t; $("theme").textContent = t === "dark" ? "Light" : "Dark"; try { localStorage.setItem("theme", t); } catch (e) {} };
let saved = "light"; try { saved = localStorage.getItem("theme") || saved; } catch (e) {}
setTheme(saved);
$("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

let timer = null, dpage = 0, lastKey = "";
const LABEL = { storage: "Reading storage", listing: "Listing folders", comparing: "Comparing files", done: "Finishing" };
const DPAGE = 20;

async function poll() {
  const st = await api("/api/phone/state"), j = st.job, busy = j.running && j.kind === "phone";
  const ready = st.devices.filter(d => d.state === "ready");
  $("dev").textContent = st.adb_error || (st.devices.length ? st.devices.map(d => `${d.model || d.serial}: ${d.state === "ready" ? "connected" : d.state === "unauthorized" ? "unlock the phone and tap Allow" : d.state}`).join("; ") : "No phone found.");
  $("scan").disabled = busy || !ready.length; $("stop").hidden = !busy; $("barBox").hidden = !busy;
  if (busy) {
    $("status").textContent = `${LABEL[j.phase] || j.phase}${j.total ? ` ${fmt(j.done)} of ${fmt(j.total)}` : ""}…`;
    $("bar").style.width = j.total ? (100 * j.done / j.total) + "%" : "8%";
    return;
  }
  clearInterval(timer); timer = null; $("status").textContent = "";
  const key = j.kind + (j.error || "") + (j.result ? "r" : "");
  if (j.kind === "phone" && key !== lastKey) { lastKey = key; if (j.error) toast(j.error); }
  draw(st);
}
function watch() { clearInterval(timer); poll(); timer = setInterval(poll, 700); }
$("scan").onclick = async () => { try { await api("/api/phone/scan", {}); watch(); } catch (e) { toast(e.message); } };
$("stop").onclick = () => api("/api/org/stop", {});
$("refresh").onclick = () => poll().catch(e => toast(e.message));

function draw(st) {
  $("report").hidden = !st.plan;
  if (!st.plan) return;
  $("allow").checked = st.allow_delete;
  const s = st.storage;
  $("cards").replaceChildren(...[["Used", `${size(s.used)} of ${size(s.total)}`], ["Free", size(s.free)], ["Files listed", fmt(st.files)], ["Duplicate sets", fmt(st.sets)], ["Could be freed", size(st.extra_bytes)]]
    .map(([k, v]) => { const d = document.createElement("div"); d.className = "c"; d.innerHTML = `<b>${esc(v)}</b><span>${k}</span>`; return d; }));
  $("storeBox").innerHTML = `<b>Biggest folders</b><ul>${s.folders.map(f => `<li>${size(f.bytes)}: ${esc(f.path)}</li>`).join("") || "<li>Nothing listed.</li>"}</ul>
    <b>Leftovers from uninstalled apps</b>${s.leftovers.length ? `<ul>${s.leftovers.map(l => `<li>${size(l.bytes)}: ${esc(l.package)} (${esc(l.where)})</li>`).join("")}</ul>` : "<p class='mx-sub'>None found.</p>"}
    ${s.note ? `<p class="mx-sub">${esc(s.note)}</p>` : ""}`;
  $("bigRows").replaceChildren(...st.large.map(f => { const tr = document.createElement("tr"); tr.innerHTML = `<td>${size(f.bytes)}</td><td class="old">${esc(f.src)}</td>`; return tr; }));
}
function tab(n) { [["Store", "paneStore"], ["Dups", "paneDups"], ["Big", "paneBig"]].forEach(([k, p]) => { $("tab" + k).setAttribute("aria-pressed", k === n); $(p).hidden = k !== n; }); if (n === "Dups") loadDups(); }
$("tabStore").onclick = () => tab("Store"); $("tabDups").onclick = () => tab("Dups"); $("tabBig").onclick = () => tab("Big");

$("allow").onchange = async e => {
  if (e.target.checked && !confirm("Allow deleting files from your phone?\n\nA phone delete is PERMANENT. There is no Recycle Bin and it cannot be undone.")) { e.target.checked = false; return; }
  await api("/api/phone/allow", { on: e.target.checked });
};
async function delOne(g, m) {
  if (!$("allow").checked) return toast("Tick 'Allow deleting from my phone' first.");
  if (m.id === g.keeper) return toast("That is the copy being kept.");
  if (!confirm(`PERMANENTLY delete this file from your phone?\n${m.src}\n\nThe kept copy stays. This cannot be undone.`)) return;
  try { const r = await api("/api/phone/delete", { gid: g.gid, id: m.id }); toast(`Deleted. ${size(r.bytes)} freed.`); await poll(); await loadDups(); } catch (e) { toast(e.message); }
}
async function delAll(g) {
  if (!$("allow").checked) return toast("Tick 'Allow deleting from my phone' first.");
  const n = g.members.length - 1;
  if (!confirm(`PERMANENTLY delete ${n} extra cop${n === 1 ? "y" : "ies"} from your phone and keep:\n${g.members.find(m => m.id === g.keeper).src}\n\nThis cannot be undone.`)) return;
  try { const r = await api("/api/phone/delete-extras", { gid: g.gid }); toast(`Deleted ${fmt(r.deleted)} file(s), ${size(r.bytes)} freed.`); await poll(); await loadDups(); } catch (e) { toast(e.message); }
}
function group(g) {
  const d = document.createElement("div"); d.className = "dg";
  d.innerHTML = `<div class="dgh"><b>${esc(g.members[0].name)}</b><span class="mx-sub">${g.members.length} copies, ${size(g.bytes)} each, ${size(g.bytes * (g.members.length - 1))} to free</span><span class="spacer"></span><button class="mx-btn small danger" data-all>Delete all extra copies</button></div>`;
  d.querySelector("[data-all]").onclick = () => delAll(g);
  g.members.forEach(m => {
    const keep = m.id === g.keeper, r = document.createElement("div");
    r.className = "dgm" + (keep ? " keep" : ""); r.tabIndex = 0;
    r.innerHTML = `<span class="tag ${keep ? "high" : "medium"}">${keep ? "Keeping" : "Copy"}</span><span class="old">${esc(m.src)}</span>${keep ? "" : '<button class="mx-btn small" data-keep>Keep this one instead</button><button class="mx-btn small danger" data-del>Delete</button>'}`;
    r.querySelector("[data-keep]")?.addEventListener("click", async () => { try { await api("/api/phone/keeper", { gid: g.gid, id: m.id }); await loadDups(); } catch (e) { toast(e.message); } });
    r.querySelector("[data-del]")?.addEventListener("click", () => delOne(g, m));
    r.onkeydown = e => { if (e.key === "Delete" && !keep) { e.preventDefault(); delOne(g, m); } };
    d.append(r);
  });
  return d;
}
async function loadDups() {
  const r = await api(`/api/phone/dups?offset=${dpage * DPAGE}&limit=${DPAGE}`);
  if (dpage && dpage * DPAGE >= r.total) { dpage = Math.max(0, Math.ceil(r.total / DPAGE) - 1); return loadDups(); }
  $("dupList").replaceChildren(...(r.groups.length ? r.groups.map(group) : [Object.assign(document.createElement("p"), { className: "mx-sub", textContent: "No exact copies found on the phone." })]));
  $("dupPage").textContent = r.total > DPAGE ? `${dpage * DPAGE + 1}–${Math.min(r.total, (dpage + 1) * DPAGE)} of ${r.total}` : "";
  $("dupPrev").hidden = $("dupNext").hidden = r.total <= DPAGE;
  $("dupPrev").disabled = dpage === 0; $("dupNext").disabled = (dpage + 1) * DPAGE >= r.total;
}
$("dupPrev").onclick = () => { dpage--; loadDups(); }; $("dupNext").onclick = () => { dpage++; loadDups(); };
poll().catch(e => toast(e.message));
