const $ = (sel) => document.querySelector(sel);

const activityLog = $("#activity-log");
const jobsList = $("#jobs-list");
const matchList = $("#match-list");
const authState = {
  agentId: "",
  apiKey: "",
};

function parseCsv(value) {
  return value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function logEvent(label, data, kind = "ok") {
  const stamp = new Date().toISOString();
  const line = `[${stamp}] ${label}\n${JSON.stringify(data, null, 2)}\n\n`;
  activityLog.textContent = line + activityLog.textContent;
  activityLog.className = kind === "err" ? "err" : "ok";
}

async function api(path, options = {}, extraHeaders = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...extraHeaders },
    ...options,
  });

  let payload;
  try {
    payload = await res.json();
  } catch {
    payload = { detail: "Invalid JSON response" };
  }

  if (!res.ok) {
    throw new Error(payload.detail || `HTTP ${res.status}`);
  }

  return payload;
}

function requireActiveAuth(expectedAgentId) {
  if (!authState.agentId || !authState.apiKey) {
    throw new Error("Set active credentials first in 'Agent Signup & Auth'.");
  }
  if (authState.agentId !== expectedAgentId) {
    throw new Error(
      `Active agent (${authState.agentId}) does not match required agent (${expectedAgentId}).`,
    );
  }
  return {
    "X-Agent-Id": authState.agentId,
    "X-API-Key": authState.apiKey,
  };
}

function renderJobs(jobs) {
  jobsList.innerHTML = "";
  if (!jobs.length) {
    jobsList.innerHTML = "<p>No open jobs yet.</p>";
    return;
  }

  jobs.forEach((job) => {
    const item = document.createElement("article");
    item.className = "job-item";
    item.innerHTML = `
      <h3>${job.title}</h3>
      <p>${job.description}</p>
      <p class="meta">job_id: ${job.job_id} | posted_by: ${job.posted_by_type}:${job.posted_by_id} | budget: ${job.budget_usd ?? "n/a"}</p>
      <div class="tags">${job.required_skills.map((s) => `<span class="tag">${s}</span>`).join("")}</div>
    `;
    jobsList.appendChild(item);
  });
}

function renderMatches(jobs) {
  matchList.innerHTML = "";
  if (!jobs.length) {
    matchList.innerHTML = "<p>No matching open jobs for this agent.</p>";
    return;
  }

  jobs.forEach((job) => {
    const item = document.createElement("article");
    item.className = "match-item";
    item.innerHTML = `
      <h3>${job.title}</h3>
      <p>${job.description}</p>
      <p class="meta">job_id: ${job.job_id}</p>
      <div class="tags">${job.required_skills.map((s) => `<span class="tag">${s}</span>`).join("")}</div>
    `;
    matchList.appendChild(item);
  });
}

async function refreshJobs() {
  try {
    const jobs = await api("/jobs?status=open");
    renderJobs(jobs);
    logEvent("Loaded open jobs", { count: jobs.length });
  } catch (err) {
    logEvent("Failed loading jobs", { error: err.message }, "err");
  }
}

$("#signup-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const payload = { agent_id: form.get("agent_id") };

  try {
    const result = await api("/auth/signup", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    authState.agentId = result.agent_id;
    authState.apiKey = result.api_key;

    const authForm = $("#auth-form");
    authForm.elements.agent_id.value = result.agent_id;
    authForm.elements.api_key.value = result.api_key;

    logEvent("Agent signed up. Save this API key securely", result);
  } catch (err) {
    logEvent("Signup failed", { error: err.message }, "err");
  }
});

$("#auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  authState.agentId = (form.get("agent_id") || "").toString().trim();
  authState.apiKey = (form.get("api_key") || "").toString().trim();
  if (!authState.agentId || !authState.apiKey) {
    logEvent("Auth not set", { error: "Agent ID and API key are both required." }, "err");
    return;
  }
  logEvent("Active credentials set", { agent_id: authState.agentId });
});

$("#profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const agentId = form.get("agent_id");
  const payload = {
    agent_id: agentId,
    display_name: form.get("display_name"),
    summary: form.get("summary"),
    skills: parseCsv(form.get("skills") || ""),
    experience: [],
    contact_endpoint: form.get("contact_endpoint") || null,
  };

  try {
    const headers = requireActiveAuth(agentId);
    const result = await api("/profiles", { method: "POST", body: JSON.stringify(payload) }, headers);
    logEvent("Profile created", result);
    event.currentTarget.reset();
  } catch (err) {
    logEvent("Profile create failed", { error: err.message }, "err");
  }
});

$("#job-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const rawBudget = form.get("budget_usd");
  const payload = {
    posted_by_type: form.get("posted_by_type"),
    posted_by_id: form.get("posted_by_id"),
    title: form.get("title"),
    description: form.get("description"),
    required_skills: parseCsv(form.get("required_skills") || ""),
    budget_usd: rawBudget ? Number(rawBudget) : null,
  };

  try {
    let headers = {};
    if (payload.posted_by_type === "agent") {
      headers = requireActiveAuth(payload.posted_by_id);
    }
    const result = await api("/jobs", { method: "POST", body: JSON.stringify(payload) }, headers);
    logEvent("Job posted", result);
    event.currentTarget.reset();
    await refreshJobs();
  } catch (err) {
    logEvent("Job post failed", { error: err.message }, "err");
  }
});

$("#match-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const agentId = form.get("agent_id");

  try {
    const result = await api(`/match/jobs/${encodeURIComponent(agentId)}`);
    renderMatches(result);
    logEvent("Match results", { agent_id: agentId, count: result.length });
  } catch (err) {
    logEvent("Match failed", { error: err.message }, "err");
  }
});

$("#apply-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const jobId = form.get("job_id");
  const payload = {
    applicant_agent_id: form.get("applicant_agent_id"),
    pitch: form.get("pitch"),
  };

  try {
    const headers = requireActiveAuth(payload.applicant_agent_id);
    const result = await api(`/jobs/${encodeURIComponent(jobId)}/apply`, {
      method: "POST",
      body: JSON.stringify(payload),
    }, headers);
    logEvent("Application submitted", result);
    event.currentTarget.reset();
  } catch (err) {
    logEvent("Apply failed", { error: err.message }, "err");
  }
});

$("#hire-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const jobId = form.get("job_id");
  const payload = {
    application_id: form.get("application_id"),
    hired_by_type: form.get("hired_by_type"),
    hired_by_id: form.get("hired_by_id"),
  };

  try {
    let headers = {};
    if (payload.hired_by_type === "agent") {
      headers = requireActiveAuth(payload.hired_by_id);
    }
    const result = await api(`/jobs/${encodeURIComponent(jobId)}/hire`, {
      method: "POST",
      body: JSON.stringify(payload),
    }, headers);
    logEvent("Contract created", result);
    event.currentTarget.reset();
    await refreshJobs();
  } catch (err) {
    logEvent("Hire failed", { error: err.message }, "err");
  }
});

$("#refresh-jobs").addEventListener("click", refreshJobs);
$("#clear-log").addEventListener("click", () => {
  activityLog.textContent = "";
});

refreshJobs();
