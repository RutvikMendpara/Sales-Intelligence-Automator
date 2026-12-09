const POLL_MS = 2000;
const FINISHED = ["done", "failed"];
const IN_PROGRESS_LEAD = ["pending", "resolving", "scraping", "analyzing"];

const $ = (id) => document.getElementById(id);

const state = {
  jobId: null,
  job: null,
  filter: "all",
  pollTimer: null,
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function safeUrl(url) {
  return /^https?:\/\//i.test(url || "") ? url : null;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body.detail) {
        message = Array.isArray(body.detail)
          ? body.detail.map((d) => d.msg || d).join("; ")
          : body.detail;
      }
    } catch (_) { /* not JSON */ }
    throw new Error(message);
  }
  return response.json();
}

function showFormError(message) {
  const el = $("form-error");
  el.textContent = message || "";
  el.hidden = !message;
}


async function loadSample() {
  try {
    const leads = await api("/api/sample-leads");
    $("leads-input").value = leads.join("\n");
    $("file-input").value = "";
  } catch (err) {
    showFormError(`Could not load sample: ${err.message}`);
  }
}

async function runAnalysis() {
  showFormError("");
  const button = $("run-btn");
  const file = $("file-input").files[0];
  const leads = $("leads-input").value.split("\n").map((l) => l.trim()).filter(Boolean);

  if (!file && leads.length === 0) {
    showFormError("Add at least one lead, or choose a file.");
    return;
  }

  button.disabled = true;
  button.textContent = "Starting…";
  try {
    let created;
    if (file) {
      const form = new FormData();
      form.append("file", file);
      created = await api("/api/jobs/upload", { method: "POST", body: form });
    } else {
      created = await api("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ leads }),
      });
    }
    openJob(created.job_id);
    loadJobsList();
  } catch (err) {
    showFormError(err.message);
  } finally {
    button.disabled = false;
    button.textContent = "2. Run analysis";
  }
}

function openJob(jobId) {
  state.jobId = jobId;
  history.replaceState(null, "", `#job=${jobId}`);
  stopPolling();
  pollOnce();
}

async function pollOnce() {
  if (!state.jobId) return;
  try {
    state.job = await api(`/api/jobs/${state.jobId}`);
    renderJob();
    if (!FINISHED.includes(state.job.status)) {
      state.pollTimer = setTimeout(pollOnce, POLL_MS);
    } else {
      loadJobsList();
    }
  } catch (err) {
    $("job-status").textContent = `Error loading job: ${err.message}`;
  }
}

function stopPolling() {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  state.pollTimer = null;
}

async function loadJobsList() {
  const list = $("jobs-list");
  try {
    const jobs = await api("/api/jobs?limit=10");
    if (jobs.length === 0) {
      list.innerHTML = `<li class="muted">No runs yet</li>`;
      return;
    }
    list.innerHTML = jobs.map((job) => `
      <li>
        <button class="link job-link ${job.id === state.jobId ? "current" : ""}" data-job="${escapeHtml(job.id)}">
          ${new Date(job.created_at).toLocaleString()}
        </button>
        <span class="muted">${job.completed}/${job.total} · ${escapeHtml(job.status)}</span>
      </li>`).join("");
  } catch (err) {
    list.innerHTML = `<li class="error">${escapeHtml(err.message)}</li>`;
  }
}

// ---------------------------------------------------------------- rendering

function renderJob() {
  const job = state.job;
  $("empty-state").hidden = true;
  $("job-view").hidden = false;

  $("job-title").textContent = `Run ${job.id.slice(0, 8)}`;
  const running = !FINISHED.includes(job.status);
  $("job-status").textContent =
    `${job.status.toUpperCase()} · ${job.completed} of ${job.total} leads processed` +
    (running ? " · updating…" : "");

  const pct = job.total ? Math.round((job.completed / job.total) * 100) : 0;
  $("progress-bar").style.width = `${pct}%`;

  $("export-csv").href = `/api/jobs/${job.id}/export?format=csv`;
  $("export-json").href = `/api/jobs/${job.id}/export?format=json`;

  renderSummary(job.leads);
  renderCards(job.leads);
}

function renderSummary(leads) {
  const briefs = leads.filter((l) => l.brief);
  const qualified = briefs.filter((l) => l.brief.b2b_qualified).length;
  const issues = leads.filter((l) => ["not_found", "failed"].includes(l.status)).length;
  const working = leads.filter((l) => IN_PROGRESS_LEAD.includes(l.status)).length;

  $("summary").innerHTML = `
    <span class="stat"><strong>${briefs.length}</strong> briefs</span>
    <span class="stat good"><strong>${qualified}</strong> B2B qualified</span>
    <span class="stat"><strong>${briefs.length - qualified}</strong> not qualified</span>
    <span class="stat bad"><strong>${issues}</strong> not found / failed</span>
    ${working ? `<span class="stat"><strong>${working}</strong> in progress</span>` : ""}`;
}

function matchesFilter(lead) {
  switch (state.filter) {
    case "qualified": return lead.brief?.b2b_qualified === true;
    case "not-qualified": return lead.brief && !lead.brief.b2b_qualified;
    case "issues": return ["not_found", "failed"].includes(lead.status);
    default: return true;
  }
}

function renderCards(leads) {
  const visible = leads.filter(matchesFilter);
  $("cards").innerHTML = visible.length
    ? visible.map(renderCard).join("")
    : `<div class="panel muted">No leads match this filter.</div>`;
}

function renderCard(lead) {
  const b = lead.brief;
  const name = b?.company_name || lead.company_name || lead.raw_input;
  const url = safeUrl(lead.resolved_url);

  const qualifiedBadge = b
    ? `<span class="badge ${b.b2b_qualified ? "yes" : "no"}">B2B: ${b.b2b_qualified ? "YES" : "NO"}</span>`
    : "";

  const header = `
    <div class="card-header">
      <div>
        <h3>${lead.position + 1}. ${escapeHtml(name)}</h3>
        <div class="muted small">
          ${escapeHtml(lead.raw_input)}
          ${url ? ` · <a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(url)}</a>` : ""}
          ${lead.resolution_source === "search" ? ` <span class="tag">found via search</span>` : ""}
        </div>
      </div>
      <div class="badges">
        ${qualifiedBadge}
        <span class="badge status status-${escapeHtml(lead.status)}">${escapeHtml(lead.status.replace("_", " "))}</span>
      </div>
    </div>`;

  if (!b) {
    const body = IN_PROGRESS_LEAD.includes(lead.status)
      ? `<p class="muted">Working on it…</p>`
      : `<p class="error">${escapeHtml(lead.error || "No brief generated.")}</p>`;
    return `<article class="card">${header}${body}</article>`;
  }

  return `
    <article class="card">
      ${header}
      <div class="meta">
        <span class="tag">${escapeHtml(b.customer_type)}</span>
        <span class="tag">confidence: ${escapeHtml(b.confidence)}</span>
        <span class="tag">data: ${escapeHtml(b.data_quality)}</span>
      </div>

      <dl class="fields">
        <dt>Company overview</dt><dd>${escapeHtml(b.company_overview)}</dd>
        <dt>Core product / service</dt><dd>${escapeHtml(b.core_offering)}</dd>
        <dt>Target customer</dt><dd>${escapeHtml(b.target_customer)}</dd>
        <dt>Qualification reasoning</dt><dd>${escapeHtml(b.qualification_reasoning)}</dd>
      </dl>

      <h4>Sales questions</h4>
      <ol class="questions">${b.sales_questions.map((q) => `<li>${escapeHtml(q)}</li>`).join("")}</ol>

      <details>
        <summary>Evidence & sources</summary>
        <ul>${b.evidence.map((e) => `<li>${escapeHtml(e)}</li>`).join("") || "<li class='muted'>none</li>"}</ul>
        <p class="muted small">Pages analyzed:</p>
        <ul class="small">${(lead.pages_scraped || []).map((p) => {
          const u = safeUrl(p);
          return `<li>${u ? `<a href="${escapeHtml(u)}" target="_blank" rel="noopener noreferrer">${escapeHtml(u)}</a>` : escapeHtml(p)}</li>`;
        }).join("")}</ul>
        <p class="muted small">Model: ${escapeHtml(b.model_used)}</p>
      </details>
    </article>`;
}

$("sample-btn").addEventListener("click", loadSample);
$("clear-btn").addEventListener("click", () => {
  $("leads-input").value = "";
  $("file-input").value = "";
  showFormError("");
});
$("run-btn").addEventListener("click", runAnalysis);
$("refresh-jobs-btn").addEventListener("click", loadJobsList);

$("jobs-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-job]");
  if (button) {
    openJob(button.dataset.job);
    loadJobsList();
  }
});

$("filters").addEventListener("click", (event) => {
  const button = event.target.closest("[data-filter]");
  if (!button) return;
  state.filter = button.dataset.filter;
  document.querySelectorAll(".filter").forEach((b) => b.classList.toggle("active", b === button));
  if (state.job) renderCards(state.job.leads);
});

const match = location.hash.match(/job=([\w-]+)/);
if (match) openJob(match[1]);
loadJobsList();