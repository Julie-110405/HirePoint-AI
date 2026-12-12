/* HirePoint AI - frontend application (plain JavaScript, no build step). */
"use strict";

// ============================================================== helpers
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (x) => Math.round(Number(x) || 0);
const fmtDate = (d) => d ? new Date(d).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "";
const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);

const STATUSES = ["new", "shortlisted", "interview", "hired", "rejected"];
const EDU_OPTIONS = ["High School", "Associate", "Bachelor", "Master", "Doctorate"];
const RING_COLORS = { strong: "#16a34a", good: "#2563eb", possible: "#f59e0b", weak: "#dc2626" };

function scoreClass(score) {
  score = Number(score);
  return score >= 80 ? "strong" : score >= 65 ? "good" : score >= 50 ? "possible" : "weak";
}
function recBadge(rec) {
  if (!rec) return '<span class="badge b-none">Not screened</span>';
  const cls = { "Strong Match": "strong", "Good Match": "good", "Possible Match": "possible", "Weak Match": "weak" }[rec] || "none";
  return `<span class="badge b-${cls}">${esc(rec)}</span>`;
}
const statusBadge = (s) => `<span class="badge b-${esc(s)}">${esc(cap(s))}</span>`;
const sevBadge = (s) => `<span class="badge sev-${esc(s)}">${esc(cap(s))}</span>`;
const typeLabel = (t) => ({ missing_info: "Missing info", duplicate: "Duplicate", inconsistency: "Inconsistency" }[t] || t);

function scoreCell(score) {
  if (score === null || score === undefined) return '<span class="muted">-</span>';
  return `<div class="score-cell"><b>${num(score)}</b><div class="bar ${scoreClass(score)}"><i style="width:${Math.min(100, Number(score))}%"></i></div></div>`;
}

function toast(message, type = "") {
  const el = document.createElement("div");
  el.className = "toast " + type;
  el.textContent = message;
  $("#toast-root").appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

function emptyState(title, text, action = "") {
  return `<div class="empty"><svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zm1 7V3.5L19.5 9H15z"/></svg><h3>${esc(title)}</h3><p>${esc(text)}</p>${action}</div>`;
}
const loading = (t = "Loading...") => `<div class="loading"><span class="spinner dark"></span><div style="margin-top:10px">${esc(t)}</div></div>`;

// ---- modal
function openModal({ title, body, footer = "", wide = false }) {
  closeModal();
  const root = $("#modal-root");
  root.innerHTML = `<div class="overlay"><div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">
      <div class="modal-head"><h3>${title}</h3><button class="close-x" aria-label="Close">&times;</button></div>
      <div class="modal-body">${body}</div>${footer ? `<div class="modal-foot">${footer}</div>` : ""}</div></div>`;
  const overlay = $(".overlay", root);
  overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) closeModal(); });
  $(".close-x", root).addEventListener("click", closeModal);
  document.body.style.overflow = "hidden";
  return root;
}
function closeModal() { $("#modal-root").innerHTML = ""; document.body.style.overflow = ""; }
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

function confirmBox(message, okLabel = "Confirm", danger = false) {
  return new Promise((resolve) => {
    const root = openModal({
      title: "Please confirm", body: `<p style="margin:0;font-size:15px">${esc(message)}</p>`,
      footer: `<button class="btn" id="c-no">Cancel</button><button class="btn ${danger ? "btn-danger" : "btn-primary"}" id="c-yes">${esc(okLabel)}</button>`,
    });
    $("#c-no", root).onclick = () => { closeModal(); resolve(false); };
    $("#c-yes", root).onclick = () => { closeModal(); resolve(true); };
  });
}

// ================================================================== auth
const state = { user: null, sub: null, welcome: false };

function showAuth() {
  $("#app-shell").classList.add("hidden");
  $("#auth-screen").classList.remove("hidden");
}
function showApp() {
  $("#auth-screen").classList.add("hidden");
  $("#app-shell").classList.remove("hidden");
  $("#user-name").textContent = state.user.full_name;
  $("#user-company").textContent = state.user.company || state.user.email;
  $("#user-avatar").textContent = (state.user.full_name || "U").trim().charAt(0).toUpperCase();
  updatePlanChip();
}
function logout() { setToken(null); state.user = null; state.sub = null; state.welcome = false; location.hash = ""; showAuth(); }

function initAuth() {
  $$("[data-auth-tab]").forEach((btn) => btn.addEventListener("click", () => {
    $$("[data-auth-tab]").forEach((b) => b.classList.toggle("active", b === btn));
    $("#login-form").classList.toggle("hidden", btn.dataset.authTab !== "login");
    $("#register-form").classList.toggle("hidden", btn.dataset.authTab !== "register");
  }));
  const submit = (formId, errId, path) => $(formId).addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("button[type=submit]", e.target), errBox = $(errId);
    errBox.textContent = ""; btn.disabled = true;
    try {
      const body = Object.fromEntries(new FormData(e.target).entries());
      const res = await api(path, { method: "POST", body });
      setToken(res.token); state.user = res.user; e.target.reset();
      await loadPlan(); showApp();
      if (path === "/auth/register") { state.welcome = true; location.hash = "#/billing"; }   // new accounts pick a plan first
      route();
    } catch (err) { errBox.textContent = err.message; }
    btn.disabled = false;
  });
  submit("#login-form", "#login-error", "/auth/login");
  submit("#register-form", "#register-error", "/auth/register");
  $("#logout-btn").addEventListener("click", logout);
  $("#menu-btn").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
  window.addEventListener("hirepoint:unauthorized", () => { if (state.user) { toast("Session expired. Please sign in again.", "error"); logout(); } });
}

// ================================================================ router
const routes = [
  { re: /^#\/dashboard$/, nav: "dashboard", title: "Dashboard", fn: viewDashboard },
  { re: /^#\/jobs$/, nav: "jobs", title: "Jobs & Screening", fn: viewJobs },
  { re: /^#\/jobs\/(\d+)$/, nav: "jobs", title: "Job Screening", fn: viewJobDetail },
  { re: /^#\/anomalies$/, nav: "anomalies", title: "Anomaly Flags", fn: viewAnomalies },
  { re: /^#\/reports(?:\/(\d+))?$/, nav: "reports", title: "Reports & Evaluation", fn: viewReports },
  { re: /^#\/billing$/, nav: "billing", title: "Plans & Billing", fn: viewBilling },
];

async function route() {
  if (!state.user) return;
  const hash = location.hash || "#/dashboard";
  const r = routes.find((x) => x.re.test(hash));
  if (!r) { location.hash = "#/dashboard"; return; }
  $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === r.nav));
  $("#page-title").textContent = r.title;
  $("#sidebar").classList.remove("open");
  closeModal();
  const view = $("#view");
  view.innerHTML = loading();
  window.scrollTo(0, 0);
  try { await r.fn(view, ...(hash.match(r.re).slice(1))); }
  catch (e) { view.innerHTML = emptyState("Something went wrong", e.message); }
}
window.addEventListener("hashchange", route);

// ============================================================= dashboard
async function viewDashboard(view) {
  const d = await api("/dashboard");
  const s = d.stats;
  const buckets = ["Strong (80-100)", "Good (65-79)", "Possible (50-64)", "Weak (0-49)"];
  const cls = ["strong", "good", "possible", "weak"];
  const counts = buckets.map((b) => Number((d.distribution.find((x) => x.bucket === b) || {}).count || 0));
  const max = Math.max(1, ...counts);
  const statusCounts = STATUSES.map((st) => [st, Number((d.by_status.find((x) => x.status === st) || {}).count || 0)]);

  view.innerHTML = `
    <div class="page-head"><div><h2>Welcome back, ${esc(state.user.full_name.split(" ")[0])}</h2>
      <p>Here is what is happening across your job postings and applicants.</p></div>
      <div class="actions"><a class="btn btn-primary" href="#/jobs">Screen resumes</a></div></div>
    <div class="stats">
      <div class="stat"><div class="label">Open jobs</div><div class="value">${s.open_jobs}</div><div class="sub">${s.total_jobs} total postings</div></div>
      <div class="stat"><div class="label">Applicants screened</div><div class="value">${s.total_applicants}</div><div class="sub">across all jobs</div></div>
      <div class="stat"><div class="label">Average match score</div><div class="value">${num(s.avg_score)}<small style="font-size:16px;color:var(--muted)">/100</small></div><div class="sub">AI-assisted estimate</div></div>
      <div class="stat"><div class="label">Shortlisted</div><div class="value">${s.shortlisted}</div><div class="sub">by you</div></div>
      <div class="stat warn"><div class="label">Flagged applicants</div><div class="value">${s.flagged}</div><div class="sub"><a href="#/anomalies">review flags</a></div></div>
    </div>
    <div class="cols">
      <div class="stack">
        <div class="card"><div class="card-head"><h3>Screening summary by job</h3><a href="#/jobs">View all</a></div>
          ${d.jobs.length ? `<div class="table-wrap"><table><thead><tr><th>Job</th><th>Status</th><th>Applicants</th><th>Avg score</th><th>Top score</th></tr></thead><tbody>
            ${d.jobs.map((j) => `<tr class="clickable" data-go="#/jobs/${j.id}"><td class="name">${esc(j.title)}</td><td>${statusBadge(j.status)}</td><td>${j.applicants}</td><td>${num(j.avg_score)}</td><td>${num(j.top_score)}</td></tr>`).join("")}
            </tbody></table></div>` : emptyState("No jobs yet", "Create your first job posting to start screening.", '<a class="btn btn-primary" href="#/jobs">Create a job</a>')}
        </div>
        <div class="card"><h3>Recent applicants</h3>
          ${d.recent.length ? `<div class="table-wrap"><table><tbody>${d.recent.map((r) => `<tr class="clickable" data-applicant="${r.id}"><td><div class="name">${esc(r.full_name || "Unnamed applicant")}</div><div class="sub">${esc(r.job_title)}</div></td><td class="muted">${fmtDate(r.created_at)}</td><td>${scoreCell(r.total_score)}</td></tr>`).join("")}</tbody></table></div>` : '<p class="muted">No applicants yet.</p>'}
        </div>
      </div>
      <div class="stack">
        <div class="card"><h3>Compatibility distribution</h3>
          <div class="hbar-list">${buckets.map((b, i) => `<div class="hbar-row"><span>${b.split(" ")[0]}<br><span class="muted" style="font-size:11px">${b.match(/\(.*\)/)[0]}</span></span><div class="bar ${cls[i]}"><i style="width:${counts[i] / max * 100}%"></i></div><b>${counts[i]}</b></div>`).join("")}</div></div>
        <div class="card"><h3>Pipeline status</h3>
          <div class="hbar-list">${statusCounts.map(([st, c]) => `<div class="hbar-row"><span>${cap(st)}</span><div class="bar"><i style="width:${c / Math.max(1, ...statusCounts.map((x) => x[1])) * 100}%"></i></div><b>${c}</b></div>`).join("")}</div></div>
        <div class="card"><h3>Top ranked applicants</h3>
          ${d.top_applicants.length ? d.top_applicants.map((t) => `<div class="result-row" style="cursor:pointer" data-applicant="${t.id}"><span>${esc(t.full_name || "Unnamed")}<br><span class="muted" style="font-size:12px">${esc(t.job_title)}</span></span><span>${recBadge(t.recommendation)} <b>${num(t.total_score)}</b></span></div>`).join("") : '<p class="muted">Upload resumes to see rankings.</p>'}</div>
      </div>
    </div>`;
  bindGo(view);
}

function bindGo(root) {
  $$("[data-go]", root).forEach((el) => el.addEventListener("click", () => { location.hash = el.dataset.go; }));
  $$("[data-applicant]", root).forEach((el) => el.addEventListener("click", () => applicantModal(el.dataset.applicant)));
}

// ================================================================== jobs
async function viewJobs(view) {
  const { jobs } = await api("/jobs");
  view.innerHTML = `
    <div class="page-head"><div><h2>Jobs &amp; Screening</h2><p>Create vacancies, define requirements, then upload resumes to screen.</p></div>
      <div class="actions"><button class="btn btn-primary" id="new-job">+ New job</button></div></div>
    ${jobs.length ? `<div class="job-grid">${jobs.map((j) => `
      <div class="card job-card">
        <div style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start"><h3>${esc(j.title)}</h3>${statusBadge(j.status)}</div>
        <div class="job-meta">${[j.department, j.location, j.employment_type].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        <div>${(j.required_skills || []).slice(0, 6).map((s) => `<span class="pill">${esc(s)}</span>`).join("")}${(j.required_skills || []).length > 6 ? `<span class="pill">+${j.required_skills.length - 6}</span>` : ""}</div>
        <div class="job-meta"><span>${esc(j.min_education)}+</span><span>${Number(j.min_experience_years)} yr exp.</span></div>
        <div class="job-foot"><span class="muted"><b style="color:var(--ink)">${j.applicant_count}</b> applicants &middot; avg <b style="color:var(--ink)">${num(j.avg_score)}</b></span>
          <span class="actions"><button class="btn btn-sm" data-edit="${j.id}">Edit</button><a class="btn btn-sm btn-primary" href="#/jobs/${j.id}">Screen</a></span></div>
      </div>`).join("")}</div>`
      : `<div class="card">${emptyState("No job postings yet", "Create a job and its required qualifications. HirePoint AI will compare applicants against it.", '<button class="btn btn-primary" id="new-job-2">+ Create your first job</button>')}</div>`}`;
  const open = () => jobModal(null, route);
  $("#new-job", view)?.addEventListener("click", open);
  $("#new-job-2", view)?.addEventListener("click", open);
  $$("[data-edit]", view).forEach((b) => b.addEventListener("click", () => jobModal(jobs.find((j) => j.id == b.dataset.edit), route)));
}

function jobModal(job, onSaved) {
  const isEdit = !!job;
  const j = job || { title: "", department: "", location: "", employment_type: "Full-time", description: "", required_skills: [],
    min_education: "Bachelor", min_experience_years: 0, weight_skills: 50, weight_education: 20, weight_experience: 30, status: "open" };
  let skills = [...(j.required_skills || [])];
  const root = openModal({
    title: isEdit ? "Edit job" : "New job posting", wide: true,
    body: `<form id="job-form" class="form">
      <label>Job title *<input name="title" required maxlength="160" value="${esc(j.title)}" placeholder="e.g. Junior Web Developer"></label>
      <div class="grid-3">
        <label>Department<input name="department" maxlength="120" value="${esc(j.department)}" placeholder="Engineering"></label>
        <label>Location<input name="location" maxlength="120" value="${esc(j.location)}" placeholder="Cebu City / Remote"></label>
        <label>Employment type<select name="employment_type">${["Full-time", "Part-time", "Contract", "Internship"].map((t) => `<option ${t === j.employment_type ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      </div>
      <label>Description<textarea name="description" maxlength="5000" placeholder="What will this person do?">${esc(j.description)}</textarea></label>
      <div><label>Required skills * <span class="muted">(press Enter or comma after each skill)</span></label>
        <div class="tag-input" id="skill-box"><input id="skill-input" placeholder="Python, JavaScript, SQL..."></div></div>
      <div class="grid-2">
        <label>Minimum education<select name="min_education">${EDU_OPTIONS.map((o) => `<option ${o === j.min_education ? "selected" : ""}>${o}</option>`).join("")}</select></label>
        <label>Minimum experience (years)<input type="number" name="min_experience_years" min="0" max="50" step="0.5" value="${Number(j.min_experience_years)}"></label>
      </div>
      <div class="weight-box"><b>Scoring weights</b> <span class="muted">- weights for the baseline (50% of final score)</span>
        ${[["weight_skills", "Skills"], ["weight_education", "Education"], ["weight_experience", "Experience"]].map(([k, l]) => `
          <div class="weight-row"><span>${l}</span><input type="range" min="0" max="100" step="5" name="${k}" value="${j[k]}"><b data-out="${k}">${j[k]}%</b></div>`).join("")}
        <div class="weight-total" id="weight-total"></div></div>
      ${isEdit ? `<label>Status<select name="status"><option value="open" ${j.status === "open" ? "selected" : ""}>Open</option><option value="closed" ${j.status === "closed" ? "selected" : ""}>Closed</option></select></label>` : ""}
      <div class="form-error" id="job-error"></div>
    </form>`,
    footer: `${isEdit ? '<button class="btn btn-danger" id="del-job" style="margin-right:auto">Delete job</button>' : ""}<button class="btn" id="job-cancel">Cancel</button><button class="btn btn-primary" id="job-save">${isEdit ? "Save changes" : "Create job"}</button>`,
  });

  const box = $("#skill-box", root), input = $("#skill-input", root);
  const drawSkills = () => {
    $$(".pill", box).forEach((p) => p.remove());
    skills.forEach((s, i) => { const p = document.createElement("span"); p.className = "pill"; p.innerHTML = `${esc(s)}<span class="x" data-i="${i}">&times;</span>`; box.insertBefore(p, input); });
    $$(".x", box).forEach((x) => x.addEventListener("click", () => { skills.splice(+x.dataset.i, 1); drawSkills(); }));
  };
  const addSkill = (raw) => raw.split(",").map((s) => s.trim()).filter(Boolean).forEach((s) => { if (!skills.some((k) => k.toLowerCase() === s.toLowerCase())) skills.push(s); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addSkill(input.value); input.value = ""; drawSkills(); }
    else if (e.key === "Backspace" && !input.value && skills.length) { skills.pop(); drawSkills(); }
  });
  input.addEventListener("blur", () => { addSkill(input.value); input.value = ""; drawSkills(); });
  box.addEventListener("click", () => input.focus());
  drawSkills();

  const form = $("#job-form", root);
  const updateWeights = () => {
    const w = ["weight_skills", "weight_education", "weight_experience"].map((k) => { const v = +form.elements[k].value; $(`[data-out=${k}]`, root).textContent = v + "%"; return v; });
    const total = w.reduce((a, b) => a + b, 0), el = $("#weight-total", root);
    el.textContent = `Total: ${total}% ${total === 100 ? "(OK)" : "- must equal 100%"}`;
    el.className = "weight-total " + (total === 100 ? "ok" : "bad");
    return total;
  };
  ["weight_skills", "weight_education", "weight_experience"].forEach((k) => form.elements[k].addEventListener("input", updateWeights));
  updateWeights();

  $("#job-cancel", root).onclick = closeModal;
  $("#job-save", root).onclick = async () => {
    addSkill(input.value); input.value = ""; drawSkills();
    const errBox = $("#job-error", root); errBox.textContent = "";
    if (!form.reportValidity()) return;
    if (!skills.length) { errBox.textContent = "Add at least one required skill."; return; }
    if (updateWeights() !== 100) { errBox.textContent = "Scoring weights must add up to exactly 100%."; return; }
    const body = Object.fromEntries(new FormData(form).entries());
    body.required_skills = skills;
    ["min_experience_years", "weight_skills", "weight_education", "weight_experience"].forEach((k) => { body[k] = Number(body[k]); });
    const btn = $("#job-save", root); btn.disabled = true;
    try {
      const res = isEdit ? await api(`/jobs/${job.id}`, { method: "PUT", body }) : await api("/jobs", { method: "POST", body });
      closeModal();
      toast(isEdit ? "Job updated." : "Job created.", "success");
      if (isEdit && Number(job.applicant_count ?? 1) > 0) {
        if (await confirmBox("Requirements may have changed. Recalculate scores for existing applicants now?", "Recalculate")) {
          await api(`/jobs/${job.id}/rescreen`, { method: "POST" }); toast("Scores recalculated.", "success");
        }
      }
      if (!isEdit) location.hash = "#/jobs/" + res.job.id; else onSaved && onSaved();
    } catch (e) { errBox.textContent = e.message; btn.disabled = false; }
  };
  const del = $("#del-job", root);
  if (del) del.onclick = async () => {
    if (!(await confirmBox(`Delete "${job.title}" and all of its applicants? This cannot be undone.`, "Delete", true))) return;
    try { await api(`/jobs/${job.id}`, { method: "DELETE" }); toast("Job deleted."); location.hash = "#/jobs"; route(); }
    catch (e) { toast(e.message, "error"); }
  };
}

// ======================================================= job detail page
async function viewJobDetail(view, id) {
  const [{ job }, { applicants }] = await Promise.all([api(`/jobs/${id}`), api(`/jobs/${id}/applicants`)]);
  let list = applicants;
  let files = [];

  view.innerHTML = `
    <a class="back" href="#/jobs">&larr; All jobs</a>
    <div class="page-head"><div><h2>${esc(job.title)} ${statusBadge(job.status)}</h2>
      <p>${[job.department, job.location, job.employment_type].filter(Boolean).map(esc).join(" &middot; ")}</p></div>
      <div class="actions"><button class="btn" id="edit-job">Edit requirements</button><button class="btn" id="rescreen-all">Recalculate scores</button>
        <a class="btn" href="#/reports/${job.id}">View report</a><button class="btn" id="csv-btn">Export CSV</button></div></div>

    <div class="card" style="margin-bottom:20px">
      <div class="grid-2" style="gap:24px">
        <div><p class="section-title">Required skills</p>${(job.required_skills || []).map((s) => `<span class="pill">${esc(s)}</span>`).join("")}
          ${job.description ? `<p class="section-title" style="margin-top:10px">Description</p><p style="margin:0;color:var(--ink-2)">${esc(job.description)}</p>` : ""}</div>
        <div><p class="section-title">Qualifications &amp; weights</p>
          <p style="margin:0 0 8px"><b>${esc(job.min_education)}</b> degree or higher &middot; <b>${Number(job.min_experience_years)}</b> year(s) experience</p>
          <div class="mini-scores"><span>Skills ${job.weight_skills}%</span><span>Education ${job.weight_education}%</span><span>Experience ${job.weight_experience}%</span></div></div>
      </div></div>

    <div class="card" style="margin-bottom:20px"><h3>Upload resumes (PDF)</h3>
      ${job.status === "open" ? `
      <div class="dropzone" id="dropzone"><svg viewBox="0 0 24 24"><path d="M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96zM14 13v4h-4v-4H7l5-5 5 5h-3z"/></svg>
        <b>Drag &amp; drop PDF resumes here, or click to browse</b><span class="muted">Up to ${maxFiles()} files at once, 10 MB each</span>
        <input type="file" id="file-input" accept=".pdf,application/pdf" multiple class="hidden"></div>
      <ul class="file-list" id="file-list"></ul>
      <div class="usage-hint" id="usage-hint"></div>
      <div class="actions" style="margin-top:14px"><button class="btn btn-primary" id="screen-btn" disabled>Screen with AI</button><button class="btn hidden" id="clear-files">Clear</button></div>
      <div id="upload-status"></div>` : '<div class="notice">This job is closed. Open it from "Edit requirements" to screen more resumes.</div>'}
    </div>

    <div class="card"><div class="card-head"><h3>Ranked applicants <span class="muted" id="count-label"></span></h3></div>
      <div class="toolbar no-print">
        <input type="search" id="f-search" placeholder="Search name, email or skill">
        <select id="f-rec"><option value="">All matches</option><option>Strong Match</option><option>Good Match</option><option>Possible Match</option><option>Weak Match</option></select>
        <select id="f-status"><option value="">All statuses</option>${STATUSES.map((s) => `<option value="${s}">${cap(s)}</option>`).join("")}</select>
        <label class="check"><input type="checkbox" id="f-flag"> Flagged only</label></div>
      <div id="applicant-table"></div></div>`;

  // ----- applicants table
  const draw = () => {
    const q = $("#f-search", view).value.trim().toLowerCase(), rec = $("#f-rec", view).value, st = $("#f-status", view).value, fl = $("#f-flag", view).checked;
    const rows = list.filter((a) =>
      (!q || [a.full_name, a.email, ...(a.skills || [])].join(" ").toLowerCase().includes(q)) &&
      (!rec || a.recommendation === rec) && (!st || a.status === st) && (!fl || Number(a.anomaly_count) > 0));
    $("#count-label", view).textContent = `(${rows.length}${rows.length !== list.length ? " of " + list.length : ""})`;
    $("#applicant-table", view).innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>#</th><th>Applicant</th><th>Score</th><th>Breakdown</th><th>Match</th><th>Flags</th><th>Status</th><th></th></tr></thead><tbody>
      ${rows.map((a) => `<tr>
        <td><div class="rank ${a.rank <= 3 ? "r" + a.rank : ""}">${a.rank}</div></td>
        <td><div class="name">${esc(a.full_name || "Unnamed applicant")}</div><div class="sub">${esc(a.email || "no email")}</div></td>
        <td>${scoreCell(a.total_score)}</td>
        <td><div class="mini-scores"><span title="Skills">S ${num(a.skills_score)}</span><span title="Education">E ${num(a.education_score)}</span><span title="Experience">X ${num(a.experience_score)}</span></div></td>
        <td>${recBadge(a.recommendation)}</td>
        <td>${Number(a.anomaly_count) ? `<span class="badge sev-medium">${a.anomaly_count} flag${a.anomaly_count > 1 ? "s" : ""}</span>` : '<span class="muted">-</span>'}</td>
        <td><select class="status-select" data-status="${a.id}">${STATUSES.map((s) => `<option value="${s}" ${s === a.status ? "selected" : ""}>${cap(s)}</option>`).join("")}</select></td>
        <td class="right nowrap"><button class="btn btn-sm" data-view="${a.id}">Details</button></td></tr>`).join("")}</tbody></table></div>`
      : emptyState(list.length ? "No applicants match the filters" : "No applicants yet", list.length ? "Try clearing the filters." : "Upload PDF resumes above to start screening.");
    $$("[data-view]", view).forEach((b) => b.addEventListener("click", () => applicantModal(b.dataset.view, reload)));
    $$("[data-status]", view).forEach((s) => s.addEventListener("change", async () => {
      try { await api(`/applicants/${s.dataset.status}`, { method: "PATCH", body: { status: s.value } });
        list.find((a) => a.id == s.dataset.status).status = s.value; toast("Status updated.", "success"); }
      catch (e) { toast(e.message, "error"); }
    }));
  };
  const reload = async () => { list = (await api(`/jobs/${id}/applicants`)).applicants; draw(); };
  ["#f-search", "#f-rec", "#f-status", "#f-flag"].forEach((s) => $(s, view).addEventListener("input", draw));
  draw();

  // ----- header buttons
  $("#edit-job", view).onclick = () => jobModal({ ...job, applicant_count: list.length }, route);
  $("#rescreen-all", view).onclick = async (e) => {
    if (!list.length) return toast("No applicants to recalculate.");
    e.target.disabled = true;
    try { const r = await api(`/jobs/${id}/rescreen`, { method: "POST" }); toast(`Recalculated ${r.rescreened} applicant(s).`, "success"); await reload(); }
    catch (er) { toast(er.message, "error"); }
    e.target.disabled = false;
  };
  $("#csv-btn", view).onclick = () => downloadFile(`/reports/job/${id}/csv`, `screening_${job.title.replace(/\W+/g, "_")}.csv`).catch((e) => toast(e.message, "error"));

  // ----- upload
  const dz = $("#dropzone", view);
  if (!dz) return;
  drawUsageHint(view);
  const input = $("#file-input", view), listEl = $("#file-list", view), screenBtn = $("#screen-btn", view), clearBtn = $("#clear-files", view);
  const drawFiles = () => {
    listEl.innerHTML = files.map((f, i) => `<li><span>${esc(f.name)} <span class="muted">(${(f.size / 1024).toFixed(0)} KB)</span></span><button class="btn btn-sm" data-rm="${i}">Remove</button></li>`).join("");
    $$("[data-rm]", listEl).forEach((b) => b.addEventListener("click", () => { files.splice(+b.dataset.rm, 1); drawFiles(); }));
    screenBtn.disabled = !files.length; clearBtn.classList.toggle("hidden", !files.length);
  };
  const addFiles = (fl) => {
    let skipped = 0;
    [...fl].forEach((f) => { if (/\.pdf$/i.test(f.name) && f.size <= 10 * 1024 * 1024 && files.length < maxFiles()) files.push(f); else skipped++; });
    if (skipped) toast(`${skipped} file(s) skipped (only PDFs up to 10 MB, max ${maxFiles()} files on your plan).`, "error");
    drawFiles();
  };
  dz.onclick = () => input.click();
  input.onchange = () => { addFiles(input.files); input.value = ""; };
  dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("drag"); };
  dz.ondragleave = () => dz.classList.remove("drag");
  dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("drag"); addFiles(e.dataTransfer.files); };
  clearBtn.onclick = () => { files = []; drawFiles(); };

  screenBtn.onclick = async () => {
    const status = $("#upload-status", view), n = files.length;
    const form = new FormData(); files.forEach((f) => form.append("files", f));
    screenBtn.disabled = true; clearBtn.classList.add("hidden");
    status.innerHTML = `<div class="processing"><span class="spinner dark"></span><div>AI is analyzing ${n} resume${n > 1 ? "s" : ""}. This takes roughly 5-15 seconds per resume. Please keep this page open.</div></div>`;
    try {
      const { results } = await api(`/jobs/${id}/upload`, { method: "POST", form });
      const okCount = results.filter((r) => r.ok).length, noAi = results.filter((r) => r.ok && !r.ai_used).length;
      status.innerHTML = `<div style="margin-top:14px"><b>${okCount} of ${results.length} resume(s) screened.</b>
        ${noAi ? `<div class="notice" style="margin:10px 0">AI was unavailable for ${noAi} file(s), so basic keyword extraction was used. Review the original resume.</div>` : ""}
        ${results.map((r) => r.ok
          ? `<div class="result-row"><span class="result-ok">&#10003; ${esc(r.file)} &rarr; ${esc(r.name || "Unnamed")}</span><span>${recBadge(r.recommendation)} <b>${num(r.total_score)}</b>${r.flags ? ` <span class="badge sev-medium">${r.flags} flag${r.flags > 1 ? "s" : ""}</span>` : ""}</span></div>`
          : `<div class="result-row"><span class="result-fail">&#10007; ${esc(r.file)}</span><span class="result-fail">${esc(r.error)}</span></div>`).join("")}</div>`;
      files = []; drawFiles(); await reload(); await loadPlan(); drawUsageHint(view);
    } catch (e) { status.innerHTML = `<div class="notice" style="margin-top:14px">${esc(e.message)}${e.status === 402 ? ' <a href="#/billing"><b>View plans</b></a>' : ""}</div>`; screenBtn.disabled = false; clearBtn.classList.remove("hidden"); }
  };
}

// ====================================================== applicant detail
async function applicantModal(id, onChange) {
  const root = openModal({ title: "Applicant details", body: loading(), wide: true });
  let data;
  try { data = await api(`/applicants/${id}`); } catch (e) { $(".modal-body", root).innerHTML = emptyState("Could not load applicant", e.message); return; }
  const { applicant: a, result: r, anomalies: flags, job } = data;
  const cls = r ? scoreClass(r.total_score) : "weak";
  const dash = r ? (Number(r.total_score) / 100) * 377 : 0;
  const edu = a.education || [], exp = a.experience || [];

  $(".modal-head h3", root).textContent = a.full_name || "Unnamed applicant";
  $(".modal-body", root).innerHTML = `
    <div class="detail-top">
      <div class="ring"><svg viewBox="0 0 140 140"><circle class="bg" cx="70" cy="70" r="60"/><circle class="fg" cx="70" cy="70" r="60" stroke="${RING_COLORS[cls]}" stroke-dasharray="${dash} 377"/></svg>
        <div class="num"><div>${r ? num(r.total_score) : "-"}<small>score</small></div></div></div>
      <div><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px">${r ? recBadge(r.recommendation) : ""}${statusBadge(a.status)}</div>
        <div class="muted" style="margin-bottom:12px">Applied for <b style="color:var(--ink)">${esc(job.title)}</b>${a.file_name ? ` &middot; ${esc(a.file_name)}` : ""}</div>
        ${r ? `<div class="grid-3" style="gap:12px">${[["Skills", r.skills_score, job.weight_skills], ["Education", r.education_score, job.weight_education], ["Experience", r.experience_score, job.weight_experience]].map(([l, v, w]) =>
          `<div><div style="display:flex;justify-content:space-between;font-weight:700;font-size:13px"><span>${l} <span class="muted">(${w}%)</span></span><span>${num(v)}</span></div><div class="bar ${scoreClass(v)}" style="margin-top:6px"><i style="width:${v}%"></i></div></div>`).join("")}</div>` : ""}</div>
    </div>

    ${r && r.ai_summary ? `<div class="ai-box"><p class="section-title">${hasAi() ? "AI recommendation" : "Basic summary"}</p><p style="margin:0">${esc(r.ai_summary)}</p>${hasAi() ? "" : '<p class="upsell">Detailed model score breakdowns are included in the Pro and Business plans. <a href="#/billing">View plans</a></p>'}</div>` : ""}

    <div class="detail-sections">
      <div>
        <p class="section-title">Contact</p>
        <p style="margin:0 0 20px">${esc(a.email || "No email")}<br>${esc(a.phone || "No phone")}<br>${esc(a.location || "")}</p>
        ${r ? `<p class="section-title">Matched skills</p><div style="margin-bottom:14px">${(r.matched_skills || []).map((s) => `<span class="pill ok">${esc(s)}</span>`).join("") || '<span class="muted">None</span>'}</div>
        <p class="section-title">Missing skills</p><div style="margin-bottom:14px">${(r.missing_skills || []).map((s) => `<span class="pill miss">${esc(s)}</span>`).join("") || '<span class="muted">None - all required skills found</span>'}</div>` : ""}
        <p class="section-title">All extracted skills</p><div>${(a.skills || []).map((s) => `<span class="pill">${esc(s)}</span>`).join("") || '<span class="muted">None found</span>'}</div>
      </div>
      <div>
        ${r && ((r.strengths || []).length || (r.concerns || []).length) ? `
          <p class="section-title">Strengths</p><ul class="list-clean" style="margin-bottom:16px">${(r.strengths || []).map((s) => `<li>${esc(s)}</li>`).join("") || "<li class='muted'>None noted</li>"}</ul>
          <p class="section-title">Concerns</p><ul class="list-clean" style="margin-bottom:16px">${(r.concerns || []).map((s) => `<li>${esc(s)}</li>`).join("") || "<li class='muted'>None noted</li>"}</ul>` : ""}
        <p class="section-title">Education</p>
        <div class="timeline" style="margin-bottom:16px">${edu.map((e) => `<div><b>${esc(e.degree || "Degree not stated")}</b><span>${[e.school, e.field, e.year].filter(Boolean).map(esc).join(" &middot; ")}</span></div>`).join("") || '<span class="muted">No education found</span>'}</div>
        <p class="section-title">Experience &middot; ${Number(a.total_experience_years)} yrs total</p>
        <div class="timeline">${exp.map((e) => `<div><b>${esc(e.title || "Role not stated")}</b><span>${[e.company, [e.start, e.end].filter(Boolean).join(" - ")].filter(Boolean).map(esc).join(" &middot; ")}</span></div>`).join("") || '<span class="muted">No work experience found</span>'}</div>
      </div>
    </div>

    <div style="margin-top:22px"><p class="section-title">Anomaly detection (${flags.filter((f) => f.type !== "system").length})</p>
      ${flags.length ? flags.map((f) => `<div class="flag">${sevBadge(f.severity)}<div><b style="font-size:12px;color:var(--muted);text-transform:uppercase">${f.type === "system" ? "System" : esc(typeLabel(f.type))}</b><div>${esc(f.message)}</div></div></div>`).join("")
        : '<div class="notice" style="background:var(--green-soft);color:var(--green)">No missing, duplicate or inconsistent information detected.</div>'}</div>
    <p class="report-note">Scores and recommendations are AI-assisted estimates to support your review. They do not replace your judgment, and the final hiring decision is yours.</p>`;

  $(".modal", root).insertAdjacentHTML("beforeend", `<div class="modal-foot">
      <button class="btn btn-danger" id="d-del" style="margin-right:auto">Delete</button>
      <select id="d-status" class="status-select" style="width:auto">${STATUSES.map((s) => `<option value="${s}" ${s === a.status ? "selected" : ""}>${cap(s)}</option>`).join("")}</select>
      <button class="btn" id="d-rescreen">Re-run AI evaluation</button><button class="btn btn-primary" id="d-close">Close</button></div>`);

  const refresh = () => { onChange ? onChange() : route(); };
  $("#d-close", root).onclick = () => closeModal();
  $("#d-status", root).onchange = async (e) => {
    try { await api(`/applicants/${id}`, { method: "PATCH", body: { status: e.target.value } }); toast("Status updated.", "success"); refresh(); }
    catch (er) { toast(er.message, "error"); }
  };
  $("#d-rescreen", root).onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = "Evaluating...";
    try { await api(`/applicants/${id}/rescreen`, { method: "POST" }); toast("Evaluation updated.", "success"); refresh(); applicantModal(id, onChange); }
    catch (er) { toast(er.message, "error"); e.target.disabled = false; e.target.textContent = "Re-run AI evaluation"; }
  };
  $("#d-del", root).onclick = async () => {
    if (!(await confirmBox("Delete this applicant and their screening results?", "Delete", true))) return;
    try { await api(`/applicants/${id}`, { method: "DELETE" }); toast("Applicant deleted."); closeModal(); refresh(); }
    catch (er) { toast(er.message, "error"); }
  };
}

// ============================================================== anomalies
async function viewAnomalies(view) {
  const { anomalies } = await api("/anomalies");
  view.innerHTML = `
    <div class="page-head"><div><h2>Anomaly Flags</h2><p>Missing information, duplicate records and possibly inconsistent details found during screening.</p></div></div>
    <div class="stats" style="margin-bottom:20px">
      ${["high", "medium", "low"].map((s) => `<div class="stat ${s === "high" ? "warn" : ""}"><div class="label">${cap(s)} severity</div><div class="value">${anomalies.filter((a) => a.severity === s).length}</div></div>`).join("")}
      ${["missing_info", "duplicate", "inconsistency"].map((t) => `<div class="stat"><div class="label">${typeLabel(t)}</div><div class="value">${anomalies.filter((a) => a.type === t).length}</div></div>`).join("")}</div>
    <div class="card"><div class="toolbar"><select id="a-type"><option value="">All types</option><option value="missing_info">Missing info</option><option value="duplicate">Duplicate</option><option value="inconsistency">Inconsistency</option></select>
      <select id="a-sev"><option value="">All severities</option><option>high</option><option>medium</option><option>low</option></select></div><div id="a-table"></div></div>`;
  const draw = () => {
    const t = $("#a-type", view).value, s = $("#a-sev", view).value;
    const rows = anomalies.filter((a) => (!t || a.type === t) && (!s || a.severity === s));
    $("#a-table", view).innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>Severity</th><th>Type</th><th>Applicant</th><th>Job</th><th>Details</th></tr></thead><tbody>
      ${rows.map((a) => `<tr class="clickable" data-applicant="${a.applicant_id}"><td>${sevBadge(a.severity)}</td><td class="nowrap">${esc(typeLabel(a.type))}</td><td class="name">${esc(a.full_name || "Unnamed")}</td><td>${esc(a.job_title)}</td><td>${esc(a.message)}</td></tr>`).join("")}</tbody></table></div>`
      : emptyState("No flags found", anomalies.length ? "Nothing matches this filter." : "Great news: no problems detected in your screened resumes.");
    $$("[data-applicant]", view).forEach((el) => el.addEventListener("click", () => applicantModal(el.dataset.applicant, route)));
  };
  $("#a-type", view).onchange = draw; $("#a-sev", view).onchange = draw; draw();
}

// ================================================================ reports
async function viewReports(view, jobId) {
  const { jobs } = await api("/jobs");
  view.innerHTML = `
    <div class="page-head"><div><h2>Reports &amp; Evaluation</h2><p>Screening results, rankings, compatibility scores and AI recommendations per job.</p></div>
      <div class="actions no-print"><select id="r-job" style="min-width:240px"><option value="">Select a job...</option>${jobs.map((j) => `<option value="${j.id}" ${String(j.id) === String(jobId) ? "selected" : ""}>${esc(j.title)} (${j.applicant_count})</option>`).join("")}</select></div></div>
    <div id="report-body">${jobId ? loading("Building report...") : `<div class="card">${emptyState("Choose a job", jobs.length ? "Select a job above to see its screening report." : "Create a job and screen some resumes first.")}</div>`}</div>`;
  $("#r-job", view).onchange = (e) => { location.hash = e.target.value ? "#/reports/" + e.target.value : "#/reports"; };
  if (!jobId) return;

  const rep = await api(`/reports/job/${jobId}`);
  const { job, summary: s, applicants: ap } = rep;
  const recs = [["Strong Match", "b-strong"], ["Good Match", "b-good"], ["Possible Match", "b-possible"], ["Weak Match", "b-weak"]];
  $("#report-body", view).innerHTML = `
    <div class="stack">
      <div class="card"><div class="card-head"><h3>${esc(job.title)} - screening summary</h3>
        <div class="actions no-print"><button class="btn btn-sm" id="r-print">Print / Save PDF</button><button class="btn btn-sm btn-primary" id="r-csv">Export CSV</button></div></div>
        <div class="stats" style="margin-bottom:18px">
          <div class="stat"><div class="label">Applicants</div><div class="value">${s.total}</div></div>
          <div class="stat"><div class="label">Average score</div><div class="value">${num(s.average)}</div></div>
          <div class="stat"><div class="label">Highest score</div><div class="value">${num(s.highest)}</div></div>
          <div class="stat warn"><div class="label">Flagged</div><div class="value">${s.flagged}</div></div></div>
        <div class="rec-cards">${recs.map(([n, c]) => `<div class="${c}"><b>${s.by_recommendation[n] || 0}</b>${n}</div>`).join("")}</div>
        ${s.skill_gaps.length ? `<p class="section-title" style="margin-top:20px">Most common skill gaps</p><div>${s.skill_gaps.map((g) => `<span class="pill miss">${esc(g.skill)} &middot; ${g.count}</span>`).join("")}</div>` : ""}
      </div>
      <div class="card"><h3>Applicant rankings &amp; AI recommendations</h3>
        ${ap.length ? `<div class="table-wrap"><table><thead><tr><th>#</th><th>Applicant</th><th>Total</th><th>Skills</th><th>Edu.</th><th>Exp.</th><th>Match</th><th>AI recommendation</th></tr></thead><tbody>
          ${ap.map((a) => `<tr class="clickable" data-applicant="${a.id}"><td><div class="rank ${a.rank <= 3 ? "r" + a.rank : ""}">${a.rank}</div></td>
            <td><div class="name">${esc(a.full_name || "Unnamed")}</div><div class="sub">${esc(a.email || "")}${Number(a.anomaly_count) ? ` &middot; <span style="color:var(--amber)">${a.anomaly_count} flag(s)</span>` : ""}</div></td>
            <td>${scoreCell(a.total_score)}</td><td>${num(a.skills_score)}</td><td>${num(a.education_score)}</td><td>${num(a.experience_score)}</td>
            <td>${recBadge(a.recommendation)}</td><td style="max-width:360px;color:var(--ink-2)">${esc(a.ai_summary || "")}</td></tr>`).join("")}</tbody></table></div>`
          : emptyState("No applicants yet", "Upload resumes on the job page to generate rankings.")}
        <p class="report-note">Generated ${new Date().toLocaleString()}. Scores blend 50% model estimate and 50% recruiter-weighted baseline: skills ${job.weight_skills}%, education ${job.weight_education}%, experience ${job.weight_experience}%. Model-based recommendations support, but never replace, the recruiter's decision.</p></div>
    </div>`;
  $("#r-print", view).onclick = () => window.print();
  $("#r-csv", view).onclick = () => downloadFile(`/reports/job/${jobId}/csv`, `screening_${job.title.replace(/\W+/g, "_")}.csv`).catch((e) => toast(e.message, "error"));
  $$("[data-applicant]", view).forEach((el) => el.addEventListener("click", () => applicantModal(el.dataset.applicant, route)));
}


// ============================================================== billing
// Companies (recruiters / HR) pay for volume, automation and deeper AI insight. Applicants never pay.
// Checkout is a DEMO: no card is collected and no money moves.
const maxFiles = () => (state.sub && state.sub.spec.files_per_upload) || 5;
const hasAi = () => !state.sub || state.sub.spec.ai_insights;
const peso = (n) => (Number(n) === 0 ? "Free" : "₱" + Number(n).toLocaleString());
const PLAN_ORDER = ["free", "pro", "business"];

async function loadPlan() {
  try { state.sub = await api("/subscription"); if (state.user) state.user.plan = state.sub.plan; }
  catch (e) { state.sub = null; }
  updatePlanChip();
}
function updatePlanChip() {
  const chip = $("#plan-chip");
  if (!chip) return;
  const p = (state.sub && state.sub.plan) || (state.user && state.user.plan) || "free";
  chip.textContent = cap(p) + " plan";
  chip.className = "plan-chip " + p;
}
function drawUsageHint(scope) {
  const el = $("#usage-hint", scope);
  if (!el || !state.sub) return;
  const { spec, usage } = state.sub;
  el.innerHTML = spec.resumes_per_month === null
    ? `${esc(spec.name)} plan: unlimited resumes this month.`
    : `${esc(spec.name)} plan: <b>${usage.resumes_this_month}</b> of ${spec.resumes_per_month} resumes used this month. <a href="#/billing">Plans</a>`;
}
function planFeatures(p) {
  const lim = (v, unit) => (v === null ? `Unlimited ${unit}` : `${v} ${unit}`);
  return [
    [lim(p.resumes_per_month, "resumes per month"), true],
    [lim(p.max_jobs, "job postings"), true],
    [`Batch upload of up to ${p.files_per_upload} resumes`, true],
    ["Weighted scoring, ranking and anomaly flags", true],
    ["Detailed model score breakdown for each applicant", p.ai_insights],
    ["CSV export of screening results", p.csv_export],
  ];
}
function usageRow(label, used, limit) {
  const pct = limit === null ? 0 : Math.min(100, (used / limit) * 100);
  const cls = limit === null ? "" : pct >= 100 ? "weak" : pct >= 80 ? "possible" : "";
  return `<div><div class="usage-row"><span>${label}</span><span>${used} / ${limit === null ? "unlimited" : limit}</span></div>
    <div class="bar ${cls}"><i style="width:${limit === null ? 6 : pct}%"></i></div></div>`;
}

async function viewBilling(view) {
  await loadPlan();
  const s = state.sub;
  if (!s) throw new Error("Could not load your plan. Please try again.");
  const cur = s.plan;
  view.innerHTML = `
    ${state.welcome ? `<div class="card welcome"><h3>Welcome to HirePoint AI, ${esc((state.user.full_name || "").split(" ")[0])}!</h3>
      <p style="margin:6px 0 14px">Choose a plan to get started. You can begin on Free and upgrade whenever you need more.</p>
      <button class="btn btn-primary" id="welcome-skip">Continue with Free</button></div>` : ""}
    <div class="page-head"><div><h2>Plans &amp; Billing</h2>
      <p>HirePoint AI is billed to companies only. <b>Applicants always apply for free.</b></p></div></div>
    <div class="card"><h3>Your plan: ${esc(s.spec.name)}</h3>
      <p class="muted" style="margin:4px 0 0">Usage resets at the start of each month.</p>
      <div class="usage-grid">
        ${usageRow("Resumes screened this month", s.usage.resumes_this_month, s.spec.resumes_per_month)}
        ${usageRow("Job postings", s.usage.jobs, s.spec.max_jobs)}
      </div></div>
    <div class="plans-grid">
      ${s.plans.map((p) => {
        const isCur = p.key === cur, up = PLAN_ORDER.indexOf(p.key) > PLAN_ORDER.indexOf(cur);
        return `<div class="plan-card ${isCur ? "current" : ""}">
          ${isCur ? '<span class="tag">Current plan</span>' : ""}
          <h3>${esc(p.name)}</h3>
          <div class="price">${p.price_php === 0 ? "₱0" : peso(p.price_php)}<small> / month</small></div>
          <p class="tagline">${esc(p.tagline)}</p>
          <ul class="feature-list">${planFeatures(p).map(([t, on]) => `<li class="${on ? "" : "off"}">${esc(t)}</li>`).join("")}</ul>
          ${isCur ? '<button class="btn btn-block" disabled>Current plan</button>'
                  : `<button class="btn btn-block ${up ? "btn-primary" : ""}" data-plan="${p.key}">${up ? "Upgrade to" : "Switch to"} ${esc(p.name)}</button>`}
        </div>`;
      }).join("")}
    </div>
    <p class="report-note">Demo mode: this project simulates checkout. No card is requested and no real payment is made.</p>
    <div class="card" style="margin-top:20px"><h3>Billing history</h3>
      ${s.history.length ? `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Plan</th><th>Amount</th><th>Status</th></tr></thead><tbody>
        ${s.history.map((h) => `<tr><td>${fmtDate(h.created_at)}</td><td>${esc(cap(h.plan))}</td><td>${h.amount_php ? peso(h.amount_php) : "₱0"}</td><td><span class="badge b-new">${esc(cap(h.status))}</span></td></tr>`).join("")}
        </tbody></table></div>` : '<p class="muted">No plan changes yet. You are on the free plan.</p>'}
    </div>`;
  const skip = $("#welcome-skip", view);
  if (skip) skip.onclick = () => { state.welcome = false; location.hash = "#/dashboard"; };
  $$("[data-plan]", view).forEach((b) => b.addEventListener("click", () => checkoutModal(s.plans.find((p) => p.key === b.dataset.plan))));
}

function checkoutModal(plan) {
  const root = openModal({
    title: `Confirm ${plan.name} plan`,
    body: `<div class="order">
        <div><span>Plan</span><b>${esc(plan.name)}</b></div>
        <div><span>Billing</span><b>Monthly</b></div>
        <div><span>Total due today</span><b>${plan.price_php === 0 ? "₱0" : peso(plan.price_php)}</b></div>
      </div>
      <div class="notice" style="margin-top:16px">Demo mode: no card is needed and no payment is collected.</div>`,
    footer: `<button class="btn" id="co-no">Cancel</button><button class="btn btn-primary" id="co-yes">${plan.price_php === 0 ? "Switch to Free" : "Confirm demo payment"}</button>`,
  });
  $("#co-no", root).onclick = closeModal;
  $("#co-yes", root).onclick = async (e) => {
    e.target.disabled = true;
    try {
      state.sub = await api("/subscription", { method: "POST", body: { plan: plan.key } });
      state.user.plan = state.sub.plan; updatePlanChip();
      closeModal(); toast(`You are now on the ${plan.name} plan.`, "success");
      if (state.welcome) { state.welcome = false; location.hash = "#/dashboard"; } else route();
    } catch (er) { toast(er.message, "error"); e.target.disabled = false; }
  };
}

// ================================================================= start
(async function init() {
  initAuth();
  if (!getToken()) { showAuth(); return; }
  try {
    const { user } = await api("/auth/me");
    state.user = user; await loadPlan(); showApp(); route();
  } catch (e) {
    if (e.status === 0) { showAuth(); $("#login-error").textContent = e.message; }
    else { setToken(null); showAuth(); }
  }
})();
