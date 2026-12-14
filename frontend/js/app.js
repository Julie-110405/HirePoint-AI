/* HirePoint AI - frontend application (plain JavaScript, no build step). */
"use strict";

// ============================================================== helpers
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (x) => Math.round(Number(x) || 0);
const fmtDate = (d) => d ? new Date(d).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "";
const closeDate = (job) => job.screening_closed_at
  ? `Closed ${new Date(job.screening_closed_at).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"})}`
  : "Closing date unavailable";
const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);

const DECISIONS = { new: "Pending Review", shortlisted: "Shortlisted for Interview", rejected: "Not Advanced" };
const HISTORICAL = { interview: "Legacy: Interview", hired: "Legacy: Hired" };
const STATUSES = Object.keys(DECISIONS);
const decisionLabel = (status) => DECISIONS[status] || HISTORICAL[status] || cap(status);
function decisionOptions(status) {
  const legacy = HISTORICAL[status] ? `<option selected disabled>${esc(HISTORICAL[status])}</option>` : "";
  return legacy + STATUSES.map((value) => `<option value="${value}" ${value === status ? "selected" : ""}>${esc(DECISIONS[value])}</option>`).join("");
}
const bulbIcon = '<svg class="bulb-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18h6m-5 3h4m-4-6a5 5 0 1 1 4 0v3h-4zM12 1v2M4 5l2 2m14-2-2 2"/></svg>';
const aiCaption = (label) => `<span class="ai-caption">${bulbIcon}${esc(label)}</span>`;
const datasetSources = () => `<div class="dataset-sources" aria-label="Model data sources">
  <a href="https://psa.gov.ph/classification/psoc" target="_blank" rel="noopener noreferrer">PSA</a>
  <a href="https://www.tesda.gov.ph/" target="_blank" rel="noopener noreferrer">TESDA</a>
  <a href="https://www.onetonline.org/" target="_blank" rel="noopener noreferrer">O*NET</a>
  <a href="https://huggingface.co/datasets/michaelozon/candidate-matching-synthetic" target="_blank" rel="noopener noreferrer">Michael Ozon’s Candidate-Job Matching Dataset</a>
</div>`;

function recommendationCard(guidance) {
  if (!guidance) return '<p class="muted">Recalculate the score to generate a recommendation.</p>';
  const tone = { "Consider for Interview": "strong", "Needs Further Review": "possible", "Not Recommended": "weak" }[guidance.label] || "none";
  return `<div class="recommendation recommendation-${tone}"><span class="badge b-${tone}">${esc(guidance.label)}</span><p>${esc(guidance.reason)}</p></div>`;
}

function screeningDecision(applicant, guidance, closed) {
  return `<div class="decision-panel" data-decision-for="${applicant.id}">
    <p class="decision-caption">${aiCaption("AI Recommendation")}</p>${recommendationCard(guidance)}
    <label class="decision-caption">Screening decision<select class="status-select" ${closed ? "disabled" : ""}>${decisionOptions(applicant.status)}</select></label>
    <span class="sub" aria-live="polite">${applicant.decision_reviewed_at ? "Recruiter decision" : "Follows AI recommendation"}</span>
    ${!closed && guidance && applicant.decision_reviewed_at ? '<button type="button" class="btn btn-sm" data-follow-ai>Follow AI recommendation</button>' : ""}
  </div>`;
}
function wireScreeningDecisions(scope, onSave) {
  $$("[data-decision-for]", scope).forEach((panel) => {
    const select = $("select", panel);
    if (select.disabled) return;
    let previous = select.value;
    const follow = $("[data-follow-ai]", panel);
    const save = async (body) => {
      select.disabled = true;
      if (follow) follow.disabled = true;
      const id = panel.dataset.decisionFor;
      try {
        const saved = await api(`/applicants/${id}`, { method: "PATCH", body });
        previous = saved.status;
        toast("Screening decision updated.", "success");
        onSave(id, saved);
      } catch (error) {
        select.value = previous;
        toast(error.message, "error");
      } finally {
        select.disabled = false;
        if (follow) follow.disabled = false;
      }
    };
    select.onchange = () => {
      if (STATUSES.includes(select.value)) void save({status: select.value});
    };
    if (follow) follow.onclick = () => save({follow_ai: true});
  });
}
function scoreBreakdown(result) {
  return `<dl class="score-breakdown">${[["Skills", result.skills_score], ["Education", result.education_score],
    ["Experience", result.experience_score]].map(([label, value]) =>
      `<div><dt>${label}</dt><dd>${value == null ? "—" : num(value) + "%"}</dd></div>`).join("")}</dl>`;
}
function resumeAction(applicant) {
  if (applicant.resume_available) return `<button type="button" class="btn btn-sm" data-resume-view="${applicant.id}">View résumé</button>`;
  if (applicant.resume_can_attach) return `<button type="button" class="btn btn-sm" data-resume-attach="${applicant.id}">Attach original PDF</button>`;
  return '<span class="sub">Original PDF unavailable</span>';
}
function wireResumeActions(scope, onAttach) {
  $$("[data-resume-view]", scope).forEach((button) => button.onclick = async () => {
    button.disabled = true;
    try {
      const file = await fetchProtectedFile(`/applicants/${button.dataset.resumeView}/resume`);
      if (!button.isConnected) return;
      const url = URL.createObjectURL(file);
      const controller = new AbortController();
      const dialog = document.createElement("dialog");
      dialog.className = "resume-viewer";
      dialog.setAttribute("aria-label", "Original résumé");
      dialog.innerHTML = `<div class="resume-viewer-head"><h3>Original résumé</h3><div class="actions">
        <a class="btn btn-sm" target="_blank" rel="noopener noreferrer">Open PDF in new tab</a>
        <form method="dialog"><button type="submit" class="btn btn-sm">Close</button></form></div></div>
        <div class="resume-pages" tabindex="0" aria-label="Original résumé pages">${loading("Loading résumé…")}</div>`;
      $("a", dialog).href = url;
      dialog.addEventListener("close", () => {
        controller.abort();
        dialog.remove();
        setTimeout(() => URL.revokeObjectURL(url), 120000);
        button.focus();
      }, {once: true});
      document.body.append(dialog);
      dialog.showModal();
      const pages = $(".resume-pages", dialog);
      await renderResumePages(file, pages, controller.signal).catch(() => {
        if (!controller.signal.aborted) {
          pages.innerHTML = '<p class="notice" role="status">This PDF could not be displayed here. Choose Open PDF in new tab to view the original.</p>';
        }
      });
    } catch (error) { toast(error.message, "error"); }
    finally { button.disabled = false; }
  });
  $$("[data-resume-attach]", scope).forEach((button) => button.onclick = () => {
    const picker = document.createElement("input");
    picker.type = "file"; picker.accept = ".pdf,application/pdf";
    picker.onchange = async () => {
      if (!picker.files.length) return;
      button.disabled = true;
      const form = new FormData();
      form.append("file", picker.files[0]);
      try {
        await api(`/applicants/${button.dataset.resumeAttach}/resume`, { method: "POST", form });
        toast("Original résumé attached.", "success");
        onAttach();
      } catch (error) { toast(error.message, "error"); }
      finally { button.disabled = false; }
    };
    picker.click();
  });
}
function qualificationOptions(hasDetails, required) {
  const chosen = !hasDetails ? "off" : required === false ? "false" : "true";
  return [["off", "Not Needed"], ["false", "Preferred"], ["true", "Required"]]
    .map(([value, label]) => `<option value="${value}" ${value === chosen ? "selected" : ""}>${label}</option>`).join("");
}
const EDU_OPTIONS = ["Any", "High School", "Associate", "Bachelor", "Master", "Doctorate"];
const RING_COLORS = { strong: "#16a34a", possible: "#f59e0b", weak: "#dc2626" };

function scoreClass(score) {
  score = Number(score);
  return score >= 80 ? "strong" : score >= 50 ? "possible" : "weak";
}
function recBadge(rec) {
  if (!rec) return '<span class="badge b-none">Not screened</span>';
  const cls = { "Strong Match": "strong", "Possible Match": "possible", "Weak Match": "weak" }[rec] || "none";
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
const loading = (label = "Loading…") => `<div class="loading" role="status">
  <div class="loader-scan-stage" aria-hidden="true">
    <i class="loader-sheet"></i><i class="loader-sheet"></i><img src="img/hirepoint-icon.svg" alt="">
    <i class="loader-corner top-left"></i><i class="loader-corner top-right"></i>
    <i class="loader-corner bottom-left"></i><i class="loader-corner bottom-right"></i>
    <i class="loader-scan-line"></i>
  </div><strong>${esc(label)}</strong>
</div>`;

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
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("dialog[open]")) closeModal(); });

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

function setSidebarOpen(open, returnFocus = false) {
  $("#sidebar").classList.toggle("open", open);
  const menu = $("#menu-btn");
  menu.setAttribute("aria-expanded", String(open));
  if (open) ($(".nav .active") || $(".nav a")).focus();
  if (returnFocus) menu.focus();
}

function showAuth() {
  setSidebarOpen(false);
  $("#app-shell").classList.add("hidden");
  $("#auth-screen").classList.remove("hidden");
}
function showApp() {
  $("#auth-screen").classList.add("hidden");
  $("#app-shell").classList.remove("hidden");
  $("#user-name").textContent = state.user.full_name;
  $("#user-company").textContent = state.user.company || state.user.email;
  const portrait = (Number(state.user.id) || 0) % 4;
  $("#user-avatar").className = `avatar avatar-${portrait}`;
  updatePlanChip();
}
function logout() { setToken(null); state.user = null; state.sub = null; state.welcome = false; location.hash = ""; showAuth(); }

function initAuth() {
  $$("[data-password-toggle]").forEach((button) => {
    const input = document.getElementById(button.getAttribute("aria-controls"));
    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.setAttribute("aria-pressed", String(show));
      button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
    input.form.addEventListener("reset", () => {
      input.type = "password";
      button.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-label", "Show password");
    });
  });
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
  $("#logout-btn").addEventListener("click", () => {
    const dialog = document.createElement("dialog");
    dialog.className = "logout-confirmation";
    dialog.setAttribute("aria-labelledby", "logout-title");
    dialog.innerHTML = `<h3 id="logout-title">Log out of HirePoint AI?</h3>
      <form method="dialog" class="actions">
        <button type="submit" class="btn" value="cancel" autofocus>Cancel</button>
        <button type="submit" class="btn btn-primary" value="logout">Log out</button>
      </form>`;
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (dialog.returnValue === "logout") logout();
    }, {once: true});
    document.body.append(dialog);
    dialog.showModal();
  });
  $("#menu-btn").addEventListener("click", () => setSidebarOpen(!$("#sidebar").classList.contains("open")));
  $("#sidebar-backdrop").addEventListener("click", () => setSidebarOpen(false, true));
  $(".nav").addEventListener("click", (e) => {
    if (e.target.closest("a") && $("#sidebar").classList.contains("open")) setSidebarOpen(false, true);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && $("#sidebar").classList.contains("open") && !$("dialog[open]")) {
      setSidebarOpen(false, true);
    }
  });
  window.matchMedia("(max-width: 980px)").addEventListener("change", () => setSidebarOpen(false));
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
  $$(".nav a").forEach((link) => {
    const active = link.dataset.nav === r.nav;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  $("#page-title").textContent = r.title;
  if ($("#sidebar").classList.contains("open")) setSidebarOpen(false, true);
  closeModal();
  const view = $("#view");
  view.innerHTML = loading(r.nav === "reports" && hash.startsWith("#/reports/") ? "Building report…" : undefined);
  window.scrollTo(0, 0);
  try { await r.fn(view, ...(hash.match(r.re).slice(1))); }
  catch (e) { view.innerHTML = emptyState("Something went wrong", e.message); }
}
window.addEventListener("hashchange", route);

// ============================================================= dashboard
async function viewDashboard(view) {
  const d = await api("/dashboard");
  const s = d.stats;
  const buckets = ["Strong (80-100)", "Possible (50–below 80)", "Weak (Below 50)"];
  const cls = ["strong", "possible", "weak"];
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
          <div class="hbar-list">${buckets.map((b, i) => `<div class="hbar-row"><span>${b.split(" ")[0]} Match<br><span class="muted" style="font-size:11px">${b.match(/\(.*\)/)[0]}</span></span><div class="bar ${cls[i]}"><i style="width:${counts[i] / max * 100}%"></i></div><b>${counts[i]}</b></div>`).join("")}</div></div>
        <div class="card"><h3>Screening decisions</h3>
          <div class="hbar-list">${statusCounts.map(([st, c]) => `<div class="hbar-row"><span>${esc(decisionLabel(st))}</span><div class="bar"><i style="width:${c / Math.max(1, ...statusCounts.map((x) => x[1])) * 100}%"></i></div><b>${c}</b></div>`).join("")}</div></div>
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
        <div class="job-meta"><span>${esc(j.min_education)}+</span><span>${Number(j.min_experience_years)} yr exp.</span>${j.status === "closed" ? `<span>${esc(closeDate(j))}</span>` : ""}</div>
        <div class="job-foot"><span class="muted"><b style="color:var(--ink)">${j.applicant_count}</b> applicants &middot; avg <b style="color:var(--ink)">${num(j.avg_score)}</b></span>
          <span class="actions"><button class="btn btn-sm" data-edit="${j.id}" ${j.status === "closed" ? "disabled" : ""}>Edit</button><a class="btn btn-sm btn-primary" href="#/jobs/${j.id}">Screen</a></span></div>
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
      <div class="job-skill-field"><label for="skill-input">Required skills * <span class="muted">(press Enter or comma after each skill)</span></label>
        <div class="tag-input" id="skill-box"><input id="skill-input" placeholder="e.g. Lesson planning, Excel, or video editing"></div><div id="skill-suggestions" aria-live="polite"></div></div>
      <div class="grid-2">
        <label>Minimum education<select name="min_education">${EDU_OPTIONS.map((o) => `<option ${o === j.min_education ? "selected" : ""}>${o}</option>`).join("")}</select></label>
        <label>Minimum experience (years)<input type="number" name="min_experience_years" min="0" max="50" step="0.5" value="${Number(j.min_experience_years)}"></label>
      </div>
      <details class="role-criteria" ${j.accepted_fields?.length || j.relevant_terms?.length || j.credential_name || (j.portfolio_mode && j.portfolio_mode !== "off") ? "open" : ""}>
        <summary>Role-specific qualifications</summary>
        <div class="grid-2">
          <div class="qualification-setting"><label>Degree check<select name="field_required">${qualificationOptions(j.accepted_fields?.length, j.field_required)}</select></label><label>Accepted degrees or fields<input name="accepted_fields" maxlength="600" value="${esc((j.accepted_fields || []).join(", "))}" placeholder="e.g. Nursing, BSN">
            <small class="muted">Separate accepted alternatives with commas.</small></label></div>
          <div class="qualification-setting"><label>Relevant experience check<select name="experience_required">${qualificationOptions(j.relevant_terms?.length, j.experience_required)}</select></label><label>Relevant role terms<input name="relevant_terms" maxlength="600" value="${esc((j.relevant_terms || []).join(", "))}" placeholder="e.g. staff nurse, registered nurse">
            <small class="muted">Matches dated job titles. Set a minimum above 0 years.</small></label></div>
          <div class="qualification-setting"><label>Credential check<select name="credential_required">${qualificationOptions(j.credential_name, j.credential_required)}</select></label><label>License or certification<input name="credential_name" maxlength="120" value="${esc(j.credential_name || "")}" placeholder="Name to verify manually"></label></div>
          <label>Portfolio or work sample<select name="portfolio_mode">${[["off", "Not Needed"], ["preferred", "Preferred"], ["required", "Required"]].map(([value, label]) => `<option value="${value}" ${value === j.portfolio_mode ? "selected" : ""}>${label}</option>`).join("")}</select></label>
        </div></details>
      <div class="weight-box"><b>Scoring weights</b> <span class="muted">apply to the weighted score only. In Hybrid, the model uses its own inputs.</span>
        ${[["weight_skills", "Skills"], ["weight_education", "Education"], ["weight_experience", "Experience"]].map(([k, l]) => `
          <div class="weight-row"><span>${l}</span><input type="range" min="0" max="100" step="5" name="${k}" value="${j[k]}"><b data-out="${k}">${j[k]}%</b></div>`).join("")}
        <div class="weight-total" id="weight-total"></div></div>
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
  const qualificationFields = [["field_required", "accepted_fields"], ["experience_required", "relevant_terms"],
    ["credential_required", "credential_name"]];
  qualificationFields.forEach(([mode, field]) => {
    const toggle = () => {
      const enabled = form.elements[mode].value !== "off";
      form.elements[field].disabled = !enabled;
      form.elements[field].required = enabled;
      form.elements[field].closest("label").hidden = !enabled;
    };
    form.elements[mode].onchange = toggle;
    toggle();
  });
  const updateWeights = () => {
    const w = ["weight_skills", "weight_education", "weight_experience"].map((k) => { const v = +form.elements[k].value; $(`[data-out=${k}]`, root).textContent = v + "%"; return v; });
    const total = w.reduce((a, b) => a + b, 0), el = $("#weight-total", root);
    el.textContent = `Total: ${total}% ${total === 100 ? "(OK)" : "- must equal 100%"}`;
    el.className = "weight-total " + (total === 100 ? "ok" : "bad");
    return total;
  };
  ["weight_skills", "weight_education", "weight_experience"].forEach((k) => form.elements[k].addEventListener("input", updateWeights));
  updateWeights();

  const keptSpellings = new Set();
  $("#job-cancel", root).onclick = closeModal;
  $("#job-save", root).onclick = async () => {
    addSkill(input.value); input.value = ""; drawSkills();
    const errBox = $("#job-error", root); errBox.textContent = "";
    if (!form.reportValidity()) return;
    if (!skills.length) { errBox.textContent = "Add at least one required skill."; return; }
    if (updateWeights() !== 100) { errBox.textContent = "Scoring weights must add up to exactly 100%."; return; }
    const body = Object.fromEntries(new FormData(form).entries());
    body.required_skills = skills;
    qualificationFields.forEach(([mode, field]) => {
      const value = body[mode] === "off" ? "" : String(body[field] || "").trim();
      body[field] = field === "credential_name" ? value : value.split(",").map((term) => term.trim()).filter(Boolean);
      body[mode] = body[mode] === "true";
    });
    ["min_experience_years", "weight_skills", "weight_education", "weight_experience"].forEach((k) => { body[k] = Number(body[k]); });
    const btn = $("#job-save", root); btn.disabled = true;
    try {
      const spellBox = $("#skill-suggestions", root);
      spellBox.innerHTML = "";
      const toCheck = skills.filter((skill) => !keptSpellings.has(skill));
      const { suggestions } = toCheck.length ? await api("/jobs/skill-suggestions", {
        method: "POST", body: { skills: toCheck }
      }) : { suggestions: [] };
      if (suggestions.length) {
        spellBox.innerHTML = suggestions.map(({ typed, suggested }, index) =>
          `<div class="result-row"><span>${bulbIcon} ${esc(typed)}: did you mean <b>${esc(suggested)}</b>?</span>
          <span><button type="button" class="btn btn-sm" data-spell-use="${index}">Use suggestion</button>
          <button type="button" class="btn btn-sm" data-spell-keep="${index}">Keep as typed</button></span></div>`
        ).join("");
        $$("[data-spell-use]", spellBox).forEach((control) => control.onclick = () => {
          const { typed, suggested } = suggestions[Number(control.dataset.spellUse)];
          const index = skills.indexOf(typed);
          if (index !== -1) skills.splice(index, 1);
          addSkill(suggested); drawSkills(); control.closest(".result-row").remove();
        });
        $$("[data-spell-keep]", spellBox).forEach((control) => control.onclick = () => {
          keptSpellings.add(suggestions[Number(control.dataset.spellKeep)].typed);
          control.closest(".result-row").remove();
        });
        errBox.textContent = "Review the skill spelling suggestions, then click Save again.";
        btn.disabled = false;
        return;
      }
      const res = isEdit ? await api(`/jobs/${job.id}`, { method: "PUT", body }) : await api("/jobs", { method: "POST", body });
      closeModal();
      toast(isEdit ? (res.rescreened ? `Job updated. Recalculated ${res.rescreened} applicant(s).` : "Job updated.") : "Job created.", "success");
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
function endScreeningModal(job, applicants) {
  const counts = Object.fromEntries(STATUSES.map(status => [status, applicants.filter(a => a.status === status).length]));
  const other = applicants.length - counts.shortlisted - counts.new - counts.rejected;
  const root = openModal({
    title: "End Job Screening",
    body: `<p>Review the decisions for <strong>${esc(job.title)}</strong> before closing.</p>
      <dl class="close-screening-counts">${["shortlisted", "new", "rejected"].map(status =>
        `<div><dt>${decisionLabel(status)}</dt><dd>${counts[status]}</dd></div>`).join("")}</dl>
      ${other ? `<p class="sub">${other} applicant(s) have a legacy decision.</p>` : ""}
      ${counts.new ? '<p class="notice">Some applicants are still pending. Go back to review them or confirm that you are ready to close.</p>' : ""}
      <p class="sub">Closing stops new uploads and unlocks the interviewer handoff.</p>
      <p class="form-error" id="close-screening-error" role="status"></p>`,
    footer: '<button type="button" class="btn" id="review-first">Back to screening</button><button type="button" class="btn btn-primary" id="confirm-end">Confirm and close</button>',
  });
  $("#review-first", root).onclick = closeModal;
  $("#confirm-end", root).onclick = async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await api(`/jobs/${job.id}/screening-status`, {
        method: "PATCH", body: {status: "closed", confirm_pending: counts.new > 0},
      });
      closeModal();
      toast("Screening closed.", "success");
      await route();
    } catch (error) {
      $("#close-screening-error", root).textContent = error.message + " Return to screening to refresh the counts.";
      button.disabled = false;
    }
  };
}

// Keep multipart overhead below the server's 60 MiB request limit.
function* uploadRequests(files) {
  const byteBudget = 50 * 1024 * 1024;
  let request = [], bytes = 0;
  for (const file of files) {
    if (request.length === 20 || bytes + file.size > byteBudget) {
      yield request;
      request = [];
      bytes = 0;
    }
    request.push(file);
    bytes += file.size;
  }
  if (request.length) yield request;
}

async function viewJobDetail(view, id) {
  const [{ job }, { applicants }] = await Promise.all([api(`/jobs/${id}`), api(`/jobs/${id}/applicants`)]);
  const closed = job.status === "closed";
  let list = applicants;
  let files = [];
  let uploading = false;

  view.innerHTML = `
    <a class="back jobs-back" href="#/jobs"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M19 12H5m7-7-7 7 7 7"/></svg>All jobs</a>
    <div class="page-head job-screening-head"><div><h2>${esc(job.title)}</h2>
      <p>${[job.department, job.location, job.employment_type].filter(Boolean).map(esc).join(" &middot; ")}</p>
      <div class="job-screening-state"><span class="badge b-${closed ? "closed" : "open"}">Screening ${closed ? "Closed" : "Open"}</span>
      <span class="sub">Created ${job.created_at ? esc(new Date(job.created_at).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"})) : "—"}</span>
      ${closed ? `<span class="sub">${esc(closeDate(job))}</span>` : ""}</div></div>
      <div class="job-screening-controls"><div class="actions"><button class="btn" id="edit-job" ${closed ? "disabled" : ""}>Edit requirements</button>
        <button class="btn" id="rescreen-all" ${closed ? "disabled" : ""}>Recalculate scores</button>
        <a class="btn" href="#/reports/${job.id}">View report</a><button class="btn" id="csv-btn">Export CSV</button>
        <button class="btn email-interviewer ${closed ? "btn-primary" : ""}" id="email-interviewer" ${closed ? "" : 'disabled aria-describedby="handoff-hint"'}><img src="img/gmail.svg" alt="">Email Interviewer</button>
        <button class="btn ${closed ? "" : "btn-primary"}" id="change-screening">${closed ? "Reopen Screening" : "End Job Screening"}</button></div>
        ${closed ? "" : '<p class="sub" id="handoff-hint">Close screening to prepare the interviewer email.</p>'}
      </div></div>

    <div class="job-criteria">
      <section class="card"><h3>Required skills</h3>
        <div class="skill-tags">${(job.required_skills || []).map((skill) => `<span class="pill">${esc(skill)}</span>`).join("")}</div>
        ${job.description ? `<div class="job-description"><h4>Description</h4><p>${esc(job.description)}</p></div>` : ""}
      </section>
      <section class="card"><h3>Qualifications &amp; weights</h3>
        <dl class="criteria-list">
          <div><dt>Education</dt><dd>${job.min_education === "Any" ? "Any level" : esc(job.min_education) + " or higher"}</dd></div>
          <div><dt>Experience</dt><dd>${Number(job.min_experience_years)} year(s) ${job.relevant_terms?.length ? "in relevant roles" : "total"}</dd></div>
          ${job.accepted_fields?.length ? `<div><dt>Accepted fields</dt><dd>${job.accepted_fields.map(esc).join(", ")}</dd></div>` : ""}
          ${job.relevant_terms?.length ? `<div><dt>Relevant roles</dt><dd>${job.relevant_terms.map(esc).join(", ")}</dd></div>` : ""}
          ${job.credential_name ? `<div><dt>Manual credential check</dt><dd>${esc(job.credential_name)}</dd></div>` : ""}
          ${job.portfolio_mode !== "off" ? `<div><dt>Portfolio</dt><dd>${esc(cap(job.portfolio_mode))}</dd></div>` : ""}
          <div><dt>Ranking</dt><dd>${Number(job.model_weight) > 0 ? aiCaption("Hybrid") : "Recruiter-weighted"}</dd></div>
        </dl>
        <div class="weight-tiles">${[["Skills", job.weight_skills], ["Education", job.weight_education], ["Experience", job.weight_experience]].map(([label, weight]) =>
          `<div><span>${label}</span><b>${Number(weight)}%</b></div>`).join("")}</div>
        ${Number(job.model_weight) > 0 ? datasetSources() : ""}
      </section>
    </div>

    <div class="card" style="margin-bottom:20px"><h3>Upload resumes (PDF)</h3>
      ${job.status === "open" ? `
      <div class="dropzone" id="dropzone"><svg viewBox="0 0 24 24"><path d="M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96zM14 13v4h-4v-4H7l5-5 5 5h-3z"/></svg>
        <b>Drag &amp; drop PDF resumes here, or click to browse</b><span class="muted">Up to ${maxFiles()} files at once, 10 MB each</span>
        <input type="file" id="file-input" accept=".pdf,application/pdf" multiple class="hidden"></div>
      <ul class="file-list" id="file-list"></ul>
      <div class="usage-hint" id="usage-hint"></div>
      <div class="actions" style="margin-top:14px"><button class="btn btn-primary" id="screen-btn" disabled>Screen résumés</button><button class="btn hidden" id="clear-files">Clear</button></div>
      <div id="upload-status"></div>` : '<div class="notice">Screening is closed. Reopen screening to accept new résumés or change decisions.</div>'}
    </div>

    <div id="ranking-notice"></div>
    <div class="card"><div class="card-head"><h3>Ranked applicants <span class="muted" id="count-label"></span></h3></div>
      <div class="toolbar no-print">
        <input type="search" id="f-search" placeholder="Search name, email or skill">
        <select id="f-rec"><option value="">All matches</option><option>Strong Match</option><option>Possible Match</option><option>Weak Match</option></select>
        <select id="f-status"><option value="">All decisions</option>${[...STATUSES, ...Object.keys(HISTORICAL).filter((key) => list.some((applicant) => applicant.status === key))].map((s) => `<option value="${s}">${esc(decisionLabel(s))}</option>`).join("")}</select>
        <label class="flag-toggle"><input type="checkbox" id="f-flag"><span class="flag-switch" aria-hidden="true"></span><span>Flagged only</span></label></div>
      <div id="applicant-table"></div></div>`;

  // ----- applicants table
  const draw = () => {
    const q = $("#f-search", view).value.trim().toLowerCase(), rec = $("#f-rec", view).value, st = $("#f-status", view).value, fl = $("#f-flag", view).checked;
    const rows = list.filter((a) =>
      (!q || [a.full_name, a.email, ...(a.skills || [])].join(" ").toLowerCase().includes(q)) &&
      (!rec || a.recommendation === rec) && (!st || a.status === st) && (!fl || Number(a.anomaly_count) > 0));
    $("#ranking-notice", view).innerHTML = list.some((applicant) => applicant.total_score == null || !applicant.interview_guidance)
      ? '<div class="notice" style="margin-bottom:14px">Some scores need recalculation. Select <b>Recalculate scores</b> to include them in the ranking.</div>' : "";
    $("#count-label", view).textContent = `(${rows.length}${rows.length !== list.length ? " of " + list.length : ""})`;
    $("#applicant-table", view).innerHTML = rows.length ? `<div class="table-wrap screening-wrap"><table class="screening-table"><colgroup><col class="col-rank"><col class="col-applicant"><col class="col-overall"><col class="col-breakdown"><col class="col-flags"><col class="col-decision"><col class="col-actions"></colgroup><thead><tr><th>#</th><th>Applicant</th><th>Overall</th><th>Score breakdown</th><th>Flags</th><th>Screening decision</th><th>Actions</th></tr></thead><tbody>
      ${rows.map((a) => `<tr>
        <td data-label="Rank"><div class="rank ${a.rank && a.rank <= 3 ? "r" + a.rank : ""}">${a.rank ?? "-"}</div></td>
        <td data-label="Applicant"><div class="name">${esc(a.full_name || "Unnamed applicant")}</div><div class="sub">${esc(a.email || "no email")}</div></td>
        <td data-label="Overall">${scoreCell(a.total_score)}${recBadge(a.recommendation)}
          ${a.resume_partial ? '<div class="sub">Partially read</div>' : ""}</td>
        <td data-label="Scores">${scoreBreakdown(a)}</td>
        <td data-label="Flags">${Number(a.anomaly_count) ? `<span class="badge sev-medium">${a.anomaly_count} flag${a.anomaly_count > 1 ? "s" : ""}</span>` : '<span class="muted">None</span>'}</td>
        <td class="screening-decision">${screeningDecision(a, a.interview_guidance, closed)}</td>
        <td class="screening-actions"><button class="btn btn-sm" data-view="${a.id}">Details</button>${resumeAction(a)}</td></tr>`).join("")}</tbody></table></div>`
      : emptyState(list.length ? "No applicants match the filters" : "No applicants yet", list.length ? "Try clearing the filters." : "Upload PDF resumes above to start screening.");
    $$("[data-view]", view).forEach((b) => b.addEventListener("click", () => applicantModal(b.dataset.view, reload)));
    wireScreeningDecisions(view, (id, result) => {
      Object.assign(list.find((applicant) => applicant.id == id), result);
      draw();
    });
    wireResumeActions(view, reload);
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
  $("#email-interviewer", view).onclick = () => interviewerModal(job);
  $("#change-screening", view).onclick = async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      if (closed) {
        await api(`/jobs/${id}/screening-status`, {method: "PATCH", body: {status: "open"}});
        toast("Screening reopened.", "success");
        await route();
      } else {
        await reload();
        endScreeningModal(job, list);
      }
    } catch (error) { toast(error.message, "error"); }
    finally { button.disabled = false; }
  };
  $("#csv-btn", view).onclick = () => downloadFile(`/reports/job/${id}/csv`, `screening_${job.title.replace(/\W+/g, "_")}.csv`).catch((e) => toast(e.message, "error"));

  // ----- upload
  const dz = $("#dropzone", view);
  if (!dz) return;
  drawUsageHint(view);
  const input = $("#file-input", view), listEl = $("#file-list", view), screenBtn = $("#screen-btn", view), clearBtn = $("#clear-files", view);
  const drawFiles = () => {
    listEl.innerHTML = files.map((f, i) => `<li><span>${esc(f.name)} <span class="muted">(${(f.size / 1024).toFixed(0)} KB)</span></span><button class="btn btn-sm" data-rm="${i}" ${uploading ? "disabled" : ""}>Remove</button></li>`).join("");
    $$("[data-rm]", listEl).forEach((b) => b.addEventListener("click", () => { files.splice(+b.dataset.rm, 1); drawFiles(); }));
    screenBtn.disabled = uploading || !files.length;
    clearBtn.disabled = uploading;
    clearBtn.classList.toggle("hidden", !files.length);
  };
  const addFiles = (fl) => {
    if (uploading) return;
    let skipped = 0;
    [...fl].forEach((f) => { if (/\.pdf$/i.test(f.name) && f.size <= 10 * 1024 * 1024 && files.length < maxFiles()) files.push(f); else skipped++; });
    if (skipped) toast(`${skipped} file(s) skipped (only PDFs up to 10 MB, max ${maxFiles()} files on your plan).`, "error");
    drawFiles();
  };
  dz.onclick = () => { if (!uploading) input.click(); };
  input.onchange = () => { addFiles(input.files); input.value = ""; };
  dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("drag"); };
  dz.ondragleave = () => dz.classList.remove("drag");
  dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("drag"); addFiles(e.dataTransfer.files); };
  clearBtn.onclick = () => { if (!uploading) { files = []; drawFiles(); } };

  screenBtn.onclick = async () => {
    if (uploading || !files.length) return;
    const status = $("#upload-status", view), total = files.length;
    const results = [];
    let error;
    uploading = true;
    drawFiles();
    try {
      for (const group of uploadRequests(files)) {
        if (!status.isConnected) return;
        status.innerHTML = loading(`Screening résumés · ${results.length} of ${total} processed`);
        const form = new FormData();
        group.forEach((file) => form.append("files", file));
        const response = await api(`/jobs/${id}/upload`, {method: "POST", form});
        results.push(...response.results);
      }
    } catch (cause) {
      error = cause;
    } finally {
      files = files.slice(results.length);
      uploading = false;
      drawFiles();
    }
    if (!status.isConnected) return;
    const okCount = results.filter((item) => item.ok).length;
    status.innerHTML = `<div class="upload-results" role="status"><b>${okCount} of ${total} résumés screened.</b>
      ${error ? `<p class="notice">${esc(error.message)} ${files.length} file(s) still selected.${error.status === 402 ? ' <a href="#/billing"><b>View plans</b></a>' : ""}</p>` : ""}
      ${results.map((r) => r.ok
          ? `<div class="result-row"><span class="result-ok">&#10003; ${esc(r.file)} &rarr; ${esc(r.name || "Unnamed")}</span><span>${recBadge(r.recommendation)} <b>${num(r.total_score)}</b>${r.resume_partial ? " · Resume partially read" : ""}${r.review_pending ? " · Needs review" : ""}${r.flags ? ` <span class="badge sev-medium">${r.flags} flag${r.flags > 1 ? "s" : ""}</span>` : ""}</span></div>`
          : `<div class="result-row"><span class="result-fail">&#10007; ${esc(r.file)}</span><span class="result-fail">${esc(r.error)}</span></div>`).join("")}</div>`;
    try {
      if (okCount) await reload();
      await loadPlan();
      if (status.isConnected) drawUsageHint(view);
    } catch (cause) {
      if (status.isConnected) toast(cause.message, "error");
    }
  };
}

function renderEvidence(title, rows) {
  return `<section class="role-criteria"><h4>${esc(title)}</h4><ul class="evidence-list">${rows.map((row) =>
    `<li><b>${esc(row.label)}</b> · ${esc(row.state)}${row.required == null ? "" : row.required ? " · Required" : " · Preferred"}<div class="muted">${esc(row.evidence)}</div></li>`).join("")}</ul></section>`;
}

function portfolioAnchor(url, label) {
  if (!url) return "";
  try {
    const parsed = new URL(url);
    if (!["https:", "http:"].includes(parsed.protocol) || parsed.username || parsed.password) return "";
    return `<a class="btn btn-sm" href="${esc(parsed.href)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`;
  } catch { return ""; }
}

function reviewForm(applicant, job, suggestions) {
  const review = applicant.review || {}, original = applicant.extracted_evidence || {}, degree = applicant.education?.[0] || {};
  return `<details class="role-criteria">
    <summary>Review evidence and portfolio</summary>
    <form id="app-review" class="form">
      ${suggestions.length ? `<div><p class="section-title">Possible spelling in the résumé</p>
        ${suggestions.map((item) => `<div class="result-row"><span>${bulbIcon}${esc(item.typed)} → <b>${esc(item.suggested)}</b><br><small>${esc(item.excerpt)}</small></span>
        <button type="button" class="btn btn-sm" data-confirm-skill="${esc(item.suggested)}">Add to reviewed skills</button></div>`).join("")}</div>` : ""}
      <label>Confirmed skills (comma separated)<input name="skills" value="${esc((applicant.skills || []).join(", "))}"></label>
      <label class="check"><input type="checkbox" name="confirm_skills" ${review.skills ? "checked" : ""}> Use this list as reviewed. A removed skill will no longer be matched from text.</label>
      <label class="check"><input type="checkbox" name="correct_education"> Replace the parsed education with a verified qualification</label>
      <div class="grid-2">
        <label>Degree title<input name="degree" maxlength="160" value="${esc(degree.degree || "")}"></label>
        <label>Field of study<input name="field" maxlength="120" value="${esc(degree.field || "")}"></label>
        <label>Education level<select name="education_level">${EDU_OPTIONS.map((level) =>
          `<option ${level === (degree.level === "Associate/Vocational" ? "Associate" : degree.level || "Any") ? "selected" : ""}>${esc(level)}</option>`).join("")}</select></label>
        <label>Verified total years<input type="number" name="total_years" min="0" max="80" step="0.1" value="${esc(review.total_years ?? "")}" placeholder="Blank to use résumé evidence"></label>
        ${job.relevant_terms?.length ? `<label>Verified relevant years<input type="number" name="relevant_years" min="0" max="80" step="0.1"
          value="${JSON.stringify(review.relevant_terms) === JSON.stringify(job.relevant_terms) ? esc(review.relevant_years ?? "") : ""}" placeholder="Blank to use résumé evidence"></label>` : ""}
      </div>
      ${job.credential_name ? `<label class="check"><input type="checkbox" name="credential_verified" ${review.verified_credential === job.credential_name ? "checked" : ""}> I verified ${esc(job.credential_name)}</label>` : ""}
      <label>Portfolio URL<input name="portfolio_url" type="url" maxlength="2048" value="${esc(applicant.portfolio_url || "")}" placeholder="https://..."></label>
      ${applicant.resume_links?.length ? `<label>Links found in the PDF<select id="resume-links"><option value="">Select a link to copy</option>${applicant.resume_links.map((url) => `<option value="${esc(url)}">${esc(url)}</option>`).join("")}</select></label>` : ""}
      <label class="check"><input type="checkbox" name="portfolio_reviewed" ${applicant.portfolio_url && review.reviewed_portfolio === applicant.portfolio_url ? "checked" : ""}> I reviewed this portfolio</label>
      <label>Recruiter notes<textarea name="notes" maxlength="1000">${esc(review.notes || "")}</textarea></label>
      ${applicant.extracted_evidence ? `<details><summary>Original extracted evidence</summary><p>${esc((original.skills || []).join(", ") || "No original skills extracted.")}</p>
        <p>${esc((original.education || []).map((item) => item.degree || item.level || "").join(" · ") || "No original education extracted.")}</p>
        <p>${esc((original.experience || []).map((item) => `${item.title || ""} (${item.start || "?"} to ${item.end || "?"})`).join(" · ") || "No original work entries extracted.")}</p></details>` : ""}
      <div><button class="btn btn-primary" type="submit">Save review and rescore</button></div>
    </form></details>`;
}

// ====================================================== applicant detail
async function applicantModal(id, onChange) {
  const root = openModal({ title: "Applicant details", body: loading(), wide: true });
  const modal = $(".modal", root);
  modal.classList.add("applicant-modal");
  modal.parentElement.classList.add("applicant-overlay");
  let data;
  try { data = await api(`/applicants/${id}`); }
  catch (e) {
    if (modal.isConnected) $(".modal-body", modal).innerHTML = emptyState("Could not load applicant", e.message);
    return;
  }
  if (!modal.isConnected) return;
  const { applicant: a, result: r, anomalies: flags, job } = data;
  const closed = job.status === "closed";
  const cls = r ? scoreClass(r.total_score) : "weak";
  const dash = r ? (Number(r.total_score) / 100) * 377 : 0;
  const edu = a.education || [], exp = a.experience || [];

  $(".modal-head h3", root).textContent = a.full_name || "Unnamed applicant";
  $(".modal-body", root).innerHTML = `
    <section class="applicant-overview" aria-label="Screening overview"><div class="detail-top">
      <div class="ring"><svg viewBox="0 0 140 140"><circle class="bg" cx="70" cy="70" r="60"/><circle class="fg" cx="70" cy="70" r="60" stroke="${RING_COLORS[cls]}" stroke-dasharray="${dash} 377"/></svg>
        <div class="num"><div>${r ? num(r.total_score) : "-"}<small>score</small></div></div></div>
      <div class="applicant-score-details"><div class="applicant-statuses">${r ? recBadge(r.recommendation) : ""}<span class="badge b-${esc(a.status)}">${esc(decisionLabel(a.status))}</span></div>
        <div class="muted" style="margin-bottom:12px">Applied for <b style="color:var(--ink)">${esc(job.title)}</b>${a.file_name ? ` &middot; ${esc(a.file_name)}` : ""}</div>
        ${r ? `<div class="grid-3" style="gap:12px">${[["Skills", r.skills_score, job.weight_skills], ["Education", r.education_score, job.weight_education], ["Experience", r.experience_score, job.weight_experience]].map(([l, v, w]) =>
          `<div><div style="display:flex;justify-content:space-between;font-weight:700;font-size:13px"><span>${l} <span class="muted">(${w}%)</span></span><span>${num(v)}</span></div><div class="bar ${scoreClass(v)}" style="margin-top:6px"><i style="width:${v}%"></i></div></div>`).join("")}</div>` : ""}</div>
    </div>

    ${r ? `<dl class="applicant-score-cards">
      <div><dt>Recruiter-weighted</dt><dd>${num(r.baseline_score)}</dd></div>
      <div><dt>${aiCaption("Random Forest")}</dt><dd>${r.model_score == null ? "Off for this job" : num(r.model_score)}</dd></div>
    </dl>
    ${r.review_pending ? '<p class="applicant-review-note"><span class="badge sev-medium">Required evidence needs review</span></p>' : ""}`
      : '<div class="notice">Recalculate to obtain a score with the current model.</div>'}
    </section>
    ${a.resume_partial ? '<div class="notice">Resume partially read. A page was unreadable or the document exceeded the extraction limit. Review the original PDF.</div>' : ""}
    <section class="applicant-panel applicant-decision">
      <h4>Review decision</h4>
      ${screeningDecision(a, r?.interview_guidance, closed)}
      ${a.legacy_screening_status && a.legacy_screening_status !== a.status ? `<p class="sub">Previous decision: ${esc(decisionLabel(a.legacy_screening_status))}</p>` : ""}
    </section>
    ${r && r.ai_summary ? `<div class="ai-box"><p class="section-title">${aiCaption("Scoring summary")}</p><p style="margin:0">${esc(r.ai_summary)}</p>${r.model_score != null ? datasetSources() : ""}</div>` : ""}

    <div class="detail-sections">
      <section class="applicant-panel">
        <h4>Contact</h4>
        <dl class="applicant-contact"><dt>Email</dt><dd>${esc(a.email || "No email")}</dd>
          <dt>Phone</dt><dd>${esc(a.phone || "No phone")}</dd>
          ${a.location ? `<dt>Location</dt><dd>${esc(a.location)}</dd>` : ""}</dl>
        ${portfolioAnchor(a.portfolio_url, "View portfolio")}
      </section>
      <section class="applicant-panel">
        <h4>Skills</h4>
        ${r ? `<p class="section-title">Matched skills</p><div style="margin-bottom:14px">${(r.matched_skills || []).map((s) => `<span class="pill ok">${esc(s)}</span>`).join("") || '<span class="muted">None</span>'}</div>
        <p class="section-title">Skills not confirmed</p><div style="margin-bottom:14px">${(r.missing_skills || []).map((s) => `<span class="pill miss">${esc(s)}</span>`).join("") || '<span class="muted">None - all required skills found</span>'}</div>` : ""}
        <p class="section-title">All extracted skills</p><div>${(a.skills || []).map((s) => `<span class="pill">${esc(s)}</span>`).join("") || '<span class="muted">None found</span>'}</div>
      </section>
      <section class="applicant-panel">
        <h4>Professional background</h4>
        <p class="section-title">Education</p>
        <div class="timeline">${edu.map((e) => `<div><b>${esc(e.degree || "Degree not stated")}</b><span>${[e.school, e.field, e.year].filter(Boolean).map(esc).join(" &middot; ")}</span></div>`).join("") || '<span class="muted">No education found</span>'}</div>
        <p class="section-title">Experience &middot; ${Number(a.total_experience_years)} yrs total</p>
        <div class="timeline">${exp.map((e) => `<div><b>${esc(e.title || "Role not stated")}</b><span>${[e.company, [e.start, e.end].filter(Boolean).join(" - ")].filter(Boolean).map(esc).join(" &middot; ")}</span></div>`).join("") || '<span class="muted">No work experience found</span>'}</div>
      </section>
      ${r ? `<section class="applicant-panel">
        <h4>Strengths &amp; concerns</h4>
        ${((r.strengths || []).length || (r.concerns || []).length) ? `
          <p class="section-title">Strengths</p><ul class="list-clean" style="margin-bottom:16px">${(r.strengths || []).map((s) => `<li>${esc(s)}</li>`).join("") || "<li class='muted'>None noted</li>"}</ul>
          <p class="section-title">Concerns</p><ul class="list-clean" style="margin-bottom:16px">${(r.concerns || []).map((s) => `<li>${esc(s)}</li>`).join("") || "<li class='muted'>None noted</li>"}</ul>` : '<p class="muted">No strengths or concerns recorded.</p>'}
      </section>` : ""}
    </div>

    ${r?.qualification_checks?.length ? renderEvidence("Qualification checks", r.qualification_checks) : ""}
    ${r?.evidence?.length ? renderEvidence("Résumé evidence for skills", r.evidence) : ""}
    ${closed ? '<p class="sub">Reopen screening to update evidence or change a decision.</p>' : reviewForm(a, job, r?.interview_guidance?.typo_suggestions || [])}
    <section class="applicant-panel"><h4>Anomaly detection <small>${flags.filter((f) => f.type !== "system").length}</small></h4>
      ${flags.length ? flags.map((f) => `<div class="flag">${sevBadge(f.severity)}<div><b style="font-size:12px;color:var(--muted);text-transform:uppercase">${f.type === "system" ? "System" : esc(typeLabel(f.type))}</b><div>${esc(f.message)}</div></div></div>`).join("")
        : '<div class="notice" style="background:var(--green-soft);color:var(--green)">No missing, duplicate or inconsistent information detected.</div>'}</section>
    <p class="report-note">Scores and recommendations are AI-assisted estimates to support your review. They do not replace your judgment, and the final hiring decision is yours.</p>`;

  $(".modal", root).insertAdjacentHTML("beforeend", `<div class="modal-foot">
      <button class="btn btn-danger" id="d-del" ${closed ? "disabled" : ""}>Delete</button>
      ${resumeAction(a)}
      <button class="btn" id="d-rescreen" ${closed ? "disabled" : ""}>Recalculate score</button><button class="btn btn-primary" id="d-close">Close</button></div>`);

  const refresh = () => { onChange ? onChange() : route(); };
  const review = $("#app-review", root);
  if (review) {
    $$("[data-confirm-skill]", review).forEach((button) => button.onclick = () => {
      const input = review.elements.skills;
      const skills = input.value.split(",").map((skill) => skill.trim()).filter(Boolean);
      if (!skills.some((skill) => skill.toLowerCase() === button.dataset.confirmSkill.toLowerCase())) {
        skills.push(button.dataset.confirmSkill);
      }
      input.value = skills.join(", ");
      review.elements.confirm_skills.checked = true;
      button.disabled = true;
      button.textContent = "Added. Save review to apply.";
    });
    $("#resume-links", root)?.addEventListener("change", (event) => {
      if (event.target.value) {
        review.elements.portfolio_url.value = event.target.value;
        review.elements.portfolio_reviewed.checked = false;
      }
    });
    review.elements.portfolio_url.addEventListener("input", () => { review.elements.portfolio_reviewed.checked = false; });
    review.addEventListener("submit", async (event) => {
      event.preventDefault();
      const body = Object.fromEntries(new FormData(review).entries());
      body.skills = body.skills.split(",").map((skill) => skill.trim()).filter(Boolean);
      body.confirm_skills = review.elements.confirm_skills.checked;
      if (!body.correct_education) ["degree", "field", "education_level"].forEach((key) => { delete body[key]; });
      if (review.elements.credential_verified) body.credential_verified = review.elements.credential_verified.checked;
      body.portfolio_reviewed = review.elements.portfolio_reviewed.checked;
      const button = review.querySelector('[type="submit"]');
      button.disabled = true;
      try {
        await api(`/applicants/${id}/review`, { method: "PUT", body });
        toast("Review saved and score updated.", "success");
        refresh();
        applicantModal(id, onChange);
      } catch (error) { toast(error.message, "error"); button.disabled = false; }
    });
  }
  $("#d-close", root).onclick = () => closeModal();
  wireScreeningDecisions(root, () => { refresh(); applicantModal(id, onChange); });
  wireResumeActions(root, () => { refresh(); applicantModal(id, onChange); });
  $("#d-rescreen", root).onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = "Evaluating...";
    try { await api(`/applicants/${id}/rescreen`, { method: "POST" }); toast("Evaluation updated.", "success"); refresh(); applicantModal(id, onChange); }
    catch (er) { toast(er.message, "error"); e.target.disabled = false; e.target.textContent = "Recalculate score"; }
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
    <div class="page-head"><div><h2>Anomaly Flags</h2><p>Rule-based screening checks flag missing information, possible duplicates and inconsistencies for your review.</p></div></div>
    <div class="stats" style="margin-bottom:20px">
      ${["high", "medium", "low"].map((s) => `<div class="stat ${s === "high" ? "warn" : ""}"><div class="label">${cap(s)} severity</div><div class="value">${anomalies.filter((a) => a.severity === s).length}</div></div>`).join("")}
      ${["missing_info", "duplicate", "inconsistency"].map((t) => `<div class="stat"><div class="label">${typeLabel(t)}</div><div class="value">${anomalies.filter((a) => a.type === t).length}</div></div>`).join("")}</div>
    <div class="card"><div class="toolbar"><select id="a-type"><option value="">All types</option><option value="missing_info">Missing info</option><option value="duplicate">Duplicate</option><option value="inconsistency">Inconsistency</option></select>
      <select id="a-sev"><option value="">All severities</option><option>high</option><option>medium</option><option>low</option></select></div><div id="a-table"></div></div>`;
  const draw = () => {
    const t = $("#a-type", view).value, s = $("#a-sev", view).value;
    const rows = anomalies.filter((a) => (!t || a.type === t) && (!s || a.severity === s));
    $("#a-table", view).innerHTML = rows.length ? `<div class="table-wrap"><table class="anomaly-table"><thead><tr><th>Severity</th><th>Type</th><th>Applicant</th><th>Job</th><th>${aiCaption("AI Detected")}</th></tr></thead><tbody>
      ${rows.map((a) => `<tr class="clickable" data-applicant="${a.applicant_id}"><td>${sevBadge(a.severity)}</td><td class="nowrap">${esc(typeLabel(a.type))}</td><td class="name">${esc(a.full_name || "Unnamed")}</td><td>${esc(a.job_title)}</td><td>${esc(a.message)}</td></tr>`).join("")}</tbody></table></div>`
      : emptyState("No flags found", anomalies.length ? "Nothing matches this filter." : "Great news: no problems detected in your screened resumes.");
    $$("[data-applicant]", view).forEach((el) => el.addEventListener("click", () => applicantModal(el.dataset.applicant, route)));
  };
  $("#a-type", view).onchange = draw; $("#a-sev", view).onchange = draw; draw();
}

// ================================================================ reports
async function viewReports(view, jobId) {
  const [{ jobs }, report] = await Promise.all([
    api("/jobs"),
    jobId ? api(`/reports/job/${jobId}`) : null,
  ]);
  view.innerHTML = `
    <div class="page-head"><div><h2>Reports &amp; Evaluation</h2><p>Screening results, rankings, compatibility scores and AI recommendations per job.</p></div>
      <div class="actions no-print"><select id="r-job"><option value="">Select a job...</option>${jobs.map((j) => `<option value="${j.id}" ${String(j.id) === String(jobId) ? "selected" : ""}>${esc(j.title)} (${j.applicant_count})</option>`).join("")}</select></div></div>
    <div id="report-body">${report ? "" : `<div class="card">${emptyState("Choose a job", jobs.length ? "Select a job above to see its screening report." : "Create a job and screen some resumes first.")}</div>`}</div>`;
  $("#r-job", view).onchange = (e) => { location.hash = e.target.value ? "#/reports/" + e.target.value : "#/reports"; };
  if (!report) return;

  const { job, summary: s, applicants: ap } = report;
  const recs = [["Strong Match", "b-strong"], ["Possible Match", "b-possible"], ["Weak Match", "b-weak"]];
  $("#report-body", view).innerHTML = `
    <div class="stack">
      <div class="card"><div class="card-head"><div><h3>${esc(job.title)} - screening summary</h3>${job.status === "closed" ? `<p class="sub">${esc(closeDate(job))}</p>` : ""}</div>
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
        ${ap.length ? `<div class="report-applicants">${ap.map((a) => `<article class="report-applicant">
          <div class="report-applicant-info"><div class="name">${a.rank ? `<span class="muted">#${a.rank}</span> ` : ""}${esc(a.full_name || "Unnamed")}</div>
          <div class="sub">${esc(a.email || "")}</div>
          <span class="badge b-${esc(a.status)}">${esc(decisionLabel(a.status))}</span>
          <button class="btn btn-sm no-print" data-applicant="${a.id}">View details</button></div>
          <div class="report-scores"><p class="decision-caption">Overall score</p>${scoreCell(a.total_score)}${scoreBreakdown(a)}</div>
          <div class="report-guidance"><p class="decision-caption">${aiCaption("AI Recommendation")}</p>${recommendationCard(a.interview_guidance)}</div>
        </article>`).join("")}</div>`
          : emptyState("No applicants yet", "Upload resumes on the job page to generate rankings.")}
        <p class="report-note">Generated ${new Date().toLocaleString()}. Ranking method: ${Number(job.model_weight)}% model estimate and ${100 - Number(job.model_weight)}% recruiter-weighted baseline. Criteria: skills ${job.weight_skills}%, education ${job.weight_education}%, experience ${job.weight_experience}%. Model-based recommendations support the recruiter’s decision.</p>${Number(job.model_weight) > 0 ? datasetSources() : ""}</div>
    </div>`;
  $("#r-print", view).onclick = () => window.print();
  $("#r-csv", view).onclick = () => downloadFile(`/reports/job/${jobId}/csv`, `screening_${job.title.replace(/\W+/g, "_")}.csv`).catch((e) => toast(e.message, "error"));
  $$("[data-applicant]", view).forEach((el) => el.addEventListener("click", () => applicantModal(el.dataset.applicant, route)));
}


// ============================================================== billing
// Companies (recruiters / HR) pay for volume, automation and deeper AI insight. Applicants never pay.
// Checkout is a DEMO: no card is collected and no money moves.
const maxFiles = () => (state.sub && state.sub.spec.files_per_upload) || 5;
const formatCount = (n) => Number(n).toLocaleString();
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
    : `${esc(spec.name)} plan: <b>${formatCount(usage.resumes_this_month)}</b> of ${formatCount(spec.resumes_per_month)} resumes used this month. <a href="#/billing">Plans</a>`;
}
function planFeatures(p) {
  const lim = (v, unit) => v === null ? `Unlimited ${unit}` : `${formatCount(v)} ${unit}`;
  return [
    [lim(p.resumes_per_month, "résumés screened per month"), true],
    ["Unlimited job postings", true],
    [`Batch upload of up to ${p.files_per_upload} résumés`, true],
    ["Weighted scoring, ranking and anomaly flags", true],
    ["Detailed model score breakdown for each applicant", p.ai_insights],
    ["CSV export of screening results", true],
    ["Email interviewer", true],
  ];
}
function usageRow(used, limit) {
  const pct = limit === null ? 0 : Math.min(100, (used / limit) * 100);
  const tone = pct >= 100 ? "weak" : pct >= 80 ? "possible" : "";
  return `<div class="usage-meter">
    <div class="usage-row"><span>Résumés screened this month</span>
      <span><strong>${formatCount(used)}</strong>${limit === null ? ' <small>Unlimited</small>' : ` / ${formatCount(limit)}`}</span></div>
    ${limit === null ? "" : `<div class="bar ${tone}" role="progressbar" aria-label="Monthly screening quota used"
      aria-valuemin="0" aria-valuemax="${limit}" aria-valuenow="${Math.min(used, limit)}"><i style="width:${pct}%"></i></div>
      <small>${formatCount(Math.max(0, limit - used))} remaining this month</small>`}
  </div>`;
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
    <section class="billing-overview">
      <div class="billing-lead"><h2>Plans &amp; Billing</h2><p>Choose how many résumés your team screens each month.</p>
        <div class="demo-note"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/></svg>Demo checkout · No payment details required</div>
      </div>
      <div class="billing-usage"><h3>Your plan <span>${esc(s.spec.name)}</span></h3>
        <p>Usage resets at the start of each month.</p>
        ${usageRow(s.usage.resumes_this_month, s.spec.resumes_per_month)}
      </div>
    </section>
    <div class="plans-grid">
      ${s.plans.map((p) => {
        const isCur = p.key === cur, up = PLAN_ORDER.indexOf(p.key) > PLAN_ORDER.indexOf(cur);
        return `<div class="plan-card tier-${p.key} ${isCur ? "current" : ""}">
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
    <div class="card" style="margin-top:20px"><h3>Billing history</h3>
      ${s.history.length ? `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Plan</th><th>Amount</th><th>Status</th></tr></thead><tbody>
        ${s.history.map((h) => `<tr><td>${fmtDate(h.created_at)}</td><td>${esc(cap(h.plan))}</td><td>${h.amount_php ? peso(h.amount_php) : "₱0"}</td><td><span class="badge b-new">${esc(cap(h.status))}</span></td></tr>`).join("")}
        </tbody></table></div>` : '<p class="muted">No plan changes yet.</p>'}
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
