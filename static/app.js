const SESSION_TOKEN_KEY = "fraud_token";
const SESSION_VIEW_KEY = "fraud_view";
const DEFAULT_SIMULATOR_TPS = 10;
const MAX_SIMULATOR_TPS = 1000;
const INTRO_DURATION_MS = 1450;
const INTRO_EXIT_MS = 240;
const savedSimulatorTps = Number(localStorage.getItem("fraud_simulator_tps"));
const initialSimulatorTps = Number.isInteger(savedSimulatorTps) && savedSimulatorTps >= 1 && savedSimulatorTps <= MAX_SIMULATOR_TPS
  ? savedSimulatorTps
  : DEFAULT_SIMULATOR_TPS;
const savedTestOffset = Number(localStorage.getItem("fraud_test_offset"));
const initialTestOffset = Number.isSafeInteger(savedTestOffset) && savedTestOffset >= 0 ? savedTestOffset : 0;
const state = {
  token: null,
  user: null,
  cases: [],
  classifications: [],
  manualReviewItems: [],
  manualReviewHistoryItems: [],
  manualReviewDrafts: new Map(),
  manualReviewTab: "pending",
  manualReviewPage: 0,
  manualReviewTotal: 0,
  manualReviewHistoryTotal: 0,
  manualReviewRequestId: 0,
  manualReviewPollTimer: null,
  caseRequestId: 0,
  classificationRequestId: 0,
  briefReviewsRequestId: 0,
  briefReviewsUseful: true,
  selected: null,
  detailRouteActive: false,
  view: "dashboard",
  dashboardPollTimer: null,
  dashboardLoading: false,
  dashboardRefreshPending: false,
  page: 0,
  pageSize: 50,
  total: 0,
  testOffset: initialTestOffset,
  simulatorRunning: false,
  simulatorTps: initialSimulatorTps,
  simulatorTpsInputDirty: false,
  simulatorVersion: 0,
  simulatorError: "",
  simulatorSyncError: "",
  simulatorPollTimer: null,
  simulatorPolling: false,
  simulatorHistory: [],
  lastSimulatorViewRefresh: 0,
  faultLabEnabled: false,
  faultLabResult: null,
  faultLabError: "",
  faultLabPreviewTxnId: null,
  monitoring: {
    adminLoadedAt: 0,
    adminLoading: false,
    pipelineLoadedAt: 0,
    pipelineLoading: false,
    queueLoadedAt: 0,
    queueLoading: false,
    mlOperationsLoadedAt: 0,
    mlOperationsLoading: false,
    kpisLoadedAt: 0,
    kpisLoading: false,
    drift: { loadedAt: 0, loading: false },
    performance: { loadedAt: 0, loading: false },
  },
};
const $ = (selector) => document.querySelector(selector);
const displayLocale = () => window.FraudPreferences?.locale() || "en-US";
let revealObserver = null;
const simulatorChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("fraud-copilot-simulator") : null;
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[char]);
const titleCase = (value) => String(value || "").replaceAll("_", " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
const riskClass = (risk) => String(risk || "").toLowerCase();
const formatProbability = (value) => escapeHtml(window.RiskReview.probability(value));

function renderValidationErrors(errors, emptyMessage = "No validation details were recorded.") {
  if (!Array.isArray(errors) || errors.length === 0) {
    return `<p class="muted">${escapeHtml(emptyMessage)}</p>`;
  }
  return `<ul class="validation-error-list">${errors.map((error) => {
    const field = String(error?.field || "Data");
    const message = String(error?.msg || "Invalid value");
    if (field === "_system" && /scoring failed after retries/i.test(message)) {
      const injected = /injected ML service failure/i.test(message);
      return `<li class="system-validation-error"><b>Scoring service</b><span>Could not score this transaction after repeated attempts. It was sent to Manual Review.</span>${injected ? "<small>Fault Injection is simulating an ML service outage.</small>" : ""}</li>`;
    }
    return `<li><b>${escapeHtml(titleCase(field))}</b><span>${escapeHtml(message)}</span></li>`;
  }).join("")}</ul>`;
}

function renderProbabilityBar(className, value) {
  const probability = window.RiskReview.probabilityValue(value);
  if (probability === null) return "";
  return `<span class="${className}" aria-hidden="true"><i style="width:${probability * 100}%"></i></span>`;
}
const statusLabel = (status) => ({
  CONFIRMED_FRAUD: "Confirmed fraud",
  DISMISSED: "Dismissed / safe",
})[status] || titleCase(status);
const decisionLabel = (action) => ({
  OUTCOME_CONFIRMED_FRAUD: "Confirmed fraud",
  OUTCOME_DISMISSED: "Dismissed / safe",
  OUTCOME_INSUFFICIENT_EVIDENCE: "Insufficient evidence",
  ESCALATE: "Escalated to Risk Lead",
  NEEDS_MORE_INFO: "Needs more info",
  CONFIRM_SIMULATED: "Confirmed (demo)",
})[action] || titleCase(action);
const OUTCOME_ACTIONS = ["CONFIRMED_FRAUD", "DISMISSED", "INSUFFICIENT_EVIDENCE"];
const decisionClass = (action) => ({
  OUTCOME_CONFIRMED_FRAUD: "fraud",
  OUTCOME_DISMISSED: "safe",
  OUTCOME_INSUFFICIENT_EVIDENCE: "pending",
  ESCALATE: "escalated",
  NEEDS_MORE_INFO: "pending",
  CONFIRM_SIMULATED: "fraud",
})[action] || "pending";
const decisionSlices = [
  { action: "OUTCOME_CONFIRMED_FRAUD", label: "Confirmed fraud", color: "#d84c67" },
  { action: "OUTCOME_DISMISSED", label: "Dismissed as safe", color: "#15936b" },
  { action: "ESCALATE", label: "Escalated", color: "#d97706" },
  { action: "NEEDS_MORE_INFO", label: "More information needed", color: "#356ae6" },
  { action: "OUTCOME_INSUFFICIENT_EVIDENCE", label: "Insufficient evidence", color: "#7658d9" },
];
const riskGroups = [
  { risk: "HIGH", label: "High Risk" },
  { risk: "MEDIUM", label: "Medium Risk" },
  { risk: "LOW", label: "Low Risk" },
];
const SIMULATOR_CHART_WINDOW_SECONDS = 300;
const decisionSummaryFields = [
  ["decision-confirmed-fraud", "confirmed_fraud"],
  ["decision-dismissed", "dismissed"],
  ["decision-insufficient-evidence", "insufficient_evidence"],
  ["decision-escalated", "escalated"],
  ["decision-needs-more-info", "needs_more_info"],
];
const decisionSummaryFrames = new WeakMap();
const showToast = (message) => {
  const toast = $("#toast");
  toast.textContent = window.FraudPreferences
    ? window.FraudPreferences.translateText(message, document.documentElement.lang)
    : message;
  toast.classList.add("show");
  setTimeout(() => toast.classList.remove("show"), 2800);
};
function animateDecisionCount(element, target) {
  const previousFrame = decisionSummaryFrames.get(element);
  if (previousFrame) cancelAnimationFrame(previousFrame);

  const parsedCurrent = Number(element.textContent.trim().replace(/,/g, ""));
  const current = Number.isFinite(parsedCurrent) ? parsedCurrent : 0;
  if (current === target || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    element.textContent = String(target);
    return;
  }

  const startedAt = performance.now();
  const duration = 550;
  const update = (now) => {
    const progress = Math.min((now - startedAt) / duration, 1);
    const eased = 1 - Math.pow(1 - progress, 3);
    element.textContent = String(Math.round(current + (target - current) * eased));
    if (progress < 1) {
      decisionSummaryFrames.set(element, requestAnimationFrame(update));
    } else {
      element.textContent = String(target);
      decisionSummaryFrames.delete(element);
    }
  };
  decisionSummaryFrames.set(element, requestAnimationFrame(update));
}
function renderDecisionSummary(decisions = {}) {
  for (const [id, field] of decisionSummaryFields) {
    const value = Number(decisions[field] ?? 0);
    animateDecisionCount($(`#${id}`), Number.isFinite(value) ? value : 0);
  }
}

async function api(path, options = {}) {
  const token = state.token;
  if (!token) throw new Error("Please sign in to continue.");
  const response = await fetch(`/api/v1${path}`, { ...options, headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...(options.headers || {}) } });
  if (state.token !== token) throw new Error("The session changed. Please retry.");
  if (response.status === 401) {
    const message = "Your session has expired. Please sign in again.";
    logout();
    showToast(message);
    throw new Error(message);
  }
  if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail || `Request failed (${response.status})`); }
  return response.status === 204 ? null : response.json();
}

async function loadFaultLabConfig() {
  try {
    const response = await fetch("/api/v1/fault-lab/config");
    const config = await response.json();
    if (!response.ok) throw new Error(config.detail || `Request failed (${response.status})`);
    state.faultLabEnabled = config.enabled === true;
  } catch (error) {
    state.faultLabEnabled = false;
    showToast(`Could not load Fault Lab configuration: ${error.message}`);
  }
  const canInject = state.user?.role === "admin";
  $("#fault-lab-nav").classList.toggle("hidden", !state.faultLabEnabled || !canInject);
  $("#fault-injection-controls").classList.toggle("hidden", !canInject);
  if (state.faultLabEnabled && canInject) await loadFaultInjectionConfig();
}

function showApp() {
  $("#intro-view").classList.add("hidden");
  $("#login-view").classList.add("hidden");
  const app = $("#app-view");
  app.classList.remove("hidden");
  app.classList.remove("app-entering");
  void app.offsetWidth;
  app.classList.add("app-entering");
}
function animateCurrentView() {
  $("#app-view").classList.toggle("dashboard-theme", ["dashboard", "admin-monitoring"].includes(state.view));
  if (revealObserver) {
    revealObserver.disconnect();
    revealObserver = null;
  }
  const views = {
    dashboard: ["#dashboard-content", ".dashboard-intro, .dashboard-kpi, .dashboard-panel"],
    "admin-monitoring": ["#admin-monitoring-content", ".section-heading, .dashboard-kpi, .dashboard-panel"],
    review: ["#review-content", "#review-kpi-grid > .kpi-card, .section-heading, .queue-card"],
    analytics: ["#review-content", "#analytics-kpi-grid > .kpi-card, .section-heading, .queue-card, .decision-summary-card"],
    classifications: ["#classifications-content", ".section-heading, .queue-card"],
    "brief-reviews": ["#brief-reviews-content", ".section-heading, .queue-card"],
    "manual-review": ["#manual-review-content", ".section-heading"],
    "fault-lab": ["#fault-lab-content", ".section-heading, .queue-card"],
    accounts: ["#accounts-content", ".section-heading, .queue-card"],
    "login-history": ["#login-history-content", ".section-heading, .queue-card"],
    "audit-log": ["#audit-log-content", ".section-heading, .queue-card"],
  };
  const [selector, revealSelector] = views[state.view];
  const section = $(selector);
  document.querySelectorAll(".page-transition, .page-reveal, .page-pending").forEach((element) => {
    element.classList.remove("page-transition", "page-reveal", "page-pending");
    element.style.removeProperty("--reveal-delay");
  });
  const prefersReducedMotion = window.matchMedia
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const dashboardVideo = $(".dashboard-background-video");
  if (dashboardVideo) {
    if (state.view === "dashboard" && !prefersReducedMotion) {
      const playback = dashboardVideo.play();
      if (playback) playback.catch((error) => console.warn("Dashboard background video could not play:", error));
    } else {
      dashboardVideo.pause();
    }
  }
  if (!section || prefersReducedMotion) return;

  const revealItems = [...section.querySelectorAll(revealSelector)];
  const summaryRevealItems = state.view === "dashboard"
    ? []
    : [...document.querySelectorAll("#analytics-decisions .decision-summary-card")];
  void section.offsetWidth;
  section.classList.add("page-transition");
  if (!("IntersectionObserver" in window)) {
    [...revealItems, ...summaryRevealItems].forEach((element, index) => {
      element.style.setProperty("--reveal-delay", `${index % 4 * 90}ms`);
      element.classList.add("page-reveal");
    });
    return;
  }
  revealItems.forEach((element) => element.classList.add("page-pending"));
  summaryRevealItems.forEach((element, index) => {
    element.style.setProperty("--reveal-delay", `${index % 4 * 90}ms`);
    element.classList.add("page-reveal");
  });
  revealObserver = new IntersectionObserver((entries, observer) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      const index = revealItems.indexOf(entry.target);
      entry.target.classList.remove("page-pending");
      entry.target.style.setProperty("--reveal-delay", `${index % 4 * 90}ms`);
      entry.target.classList.add("page-reveal");
      observer.unobserve(entry.target);
    });
  }, { threshold: 0.08, rootMargin: "0px 0px -48px 0px" });
  revealItems.forEach((element) => revealObserver.observe(element));
}
function startDashboardPolling() {
  if (state.dashboardPollTimer !== null) return;
  state.dashboardPollTimer = setInterval(() => {
    if (state.token && state.view === "dashboard") void loadDashboard();
    if (state.token && state.view === "admin-monitoring") void loadAdminMonitoring();
  }, 10000);
}
function startSimulatorPolling() {
  if (state.simulatorPollTimer !== null) return;
  if (state.user?.role !== "admin") return;
  state.simulatorPollTimer = setInterval(() => {
    if (state.token && state.view === "admin-monitoring") {
      void loadMlOperations();
      void loadOperationsKpis();
    }
    void syncSimulatorState().catch((error) => {
      if (state.simulatorSyncError !== error.message) showToast(error.message);
      state.simulatorSyncError = error.message;
    });
  }, 1000);
}
function showIntro() {
  const intro = $("#intro-view");
  intro.classList.remove("hidden", "intro-exiting");
  $("#login-view").classList.add("hidden");
  $("#app-view").classList.add("hidden");
  setTimeout(() => {
    if (intro.classList.contains("hidden")) return;
    intro.classList.add("intro-exiting");
    setTimeout(() => {
      if (!intro.classList.contains("hidden")) showLogin();
    }, INTRO_EXIT_MS);
  }, INTRO_DURATION_MS);
}
function showLogin() {
  const intro = $("#intro-view");
  intro.classList.add("hidden");
  intro.classList.remove("intro-exiting");
  const profileDialog = $("#profile-dialog");
  if (profileDialog.open) profileDialog.close();
  const dashboardVideo = $(".dashboard-background-video");
  if (dashboardVideo) dashboardVideo.pause();
  const login = $("#login-view");
  login.classList.remove("hidden", "login-entering");
  void login.offsetWidth;
  login.classList.add("login-entering");
  const app = $("#app-view");
  app.classList.add("hidden");
  app.classList.remove("app-entering");
  document.querySelectorAll(".page-transition, .page-reveal").forEach((element) => {
    element.classList.remove("page-transition", "page-reveal");
    element.style.removeProperty("--reveal-delay");
  });
  if (state.simulatorPollTimer !== null) clearInterval(state.simulatorPollTimer);
  state.simulatorPollTimer = null;
  if (state.dashboardPollTimer !== null) clearInterval(state.dashboardPollTimer);
  state.dashboardPollTimer = null;
}
function renderBrief(brief, riskLevel) {
  if (!brief) return riskLevel === "LOW"
    ? "Briefs are available for medium- and high-risk cases. You can still review this case and add notes."
    : "Brief is being generated or is not yet available.";
  if (typeof brief === "string") return "No case brief available.";
  const decimalFormat = new Intl.NumberFormat("en-US", {
    useGrouping: false, minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
  const formatFact = (text) => escapeHtml(text.replace(/-?\b\d+\.\d{3,}\b/g, (value) => decimalFormat.format(value)));
  const insights = brief.insights?.length ? brief.insights : brief.insight ? [brief.insight] : [];
  const insightCards = insights.map((insight) => `<article class="brief-insight">
    <h6>${escapeHtml(insight.title)}</h6>
    <p>${formatFact(insight.deduction)}</p>
    ${insight.decision_relevance ? `<p><strong>Why it matters</strong> ${formatFact(insight.decision_relevance)}</p>` : ""}
    <p><strong>What to verify</strong> ${formatFact(insight.next_check)}</p>
    <details><summary>Insight evidence</summary><ul>${Object.values(insight.evidence).map((fact) => `<li>${formatFact(fact)}</li>`).join("")}</ul></details>
  </article>`).join("");
  const insightHtml = insights.length ? `<section class="brief-insights" aria-labelledby="brief-insight-heading">
    <h5 id="brief-insight-heading">${insights.length === 1 ? "Analyst insight" : "Analyst insights"}</h5>
    ${insightCards}
  </section>` : "";
  const checklist = (brief.checklist || []).map((item) => {
    const facts = (item.action || "").split(/\n+|(?<=\.)\s+(?=[A-Z])/u).map(formatFact).join("<br>");
    const rule = item.rule_code ? ` <small>(${escapeHtml(item.rule_code)})</small>` : "";
    const rationale = item.rationale ? `<p class="brief-rationale">${formatFact(item.rationale)}</p>` : "";
    return `<li><p class="brief-facts">${facts}${rule}</p>${rationale}</li>`;
  }).join("");
  const supportingFacts = (brief.checklist || []).some((item) => item.rationale)
    ? (brief.key_signals || []).map((fact) => `<li>${formatFact(fact)}</li>`).join("") : "";
  return (brief.source === "rule_based" ? `<p class="brief-fallback-label">Rule-based fallback</p>` : "")
    + insightHtml
    + (checklist ? `<ol class="investigation-checklist">${checklist}</ol>` : `<p>No case brief available.</p>`)
    + (supportingFacts ? `<details class="brief-supporting-facts"><summary>Supporting case facts</summary><ul>${supportingFacts}</ul></details>` : "");
}
function renderEvidence(item) {
  if (!item.brief_status) return `<span class="evidence muted-label">No brief</span>`;
  const label = item.brief_status === "READY" ? "Brief ready" : titleCase(item.brief_status);
  return `<span class="evidence evidence-${riskClass(item.brief_status)}">${escapeHtml(label)}</span>`;
}

function briefFeedbackStatus(useful) {
  return `Saved as ${useful ? "Useful" : "Not useful"}.`;
}

function renderBriefFeedback(item, editing = false) {
  if (!item.brief_feedback_version) return "";
  const feedback = item.brief_feedback;
  if (feedback && !editing) {
    return `<div class="brief-feedback-saved">
      <p role="status">${briefFeedbackStatus(feedback.useful)}</p>
      ${feedback.note ? `<p class="brief-feedback-note">${escapeHtml(feedback.note)}</p>` : ""}
      <button class="secondary-button" type="button" data-edit-feedback>Edit feedback</button>
    </div>`;
  }
  return `<form id="brief-feedback-form" class="brief-feedback-form">
    <fieldset>
      <legend>Was this brief useful?</legend>
      <div class="brief-feedback-options">
        <label><input type="radio" name="useful" value="true" required${feedback?.useful === true ? " checked" : ""}> Useful</label>
        <label><input type="radio" name="useful" value="false"${feedback?.useful === false ? " checked" : ""}> Not useful</label>
      </div>
      <label for="brief-feedback-note" class="decision-note-label">Feedback note <span>(optional)</span></label>
      <textarea id="brief-feedback-note" name="note" rows="2" maxlength="1000">${escapeHtml(feedback?.note || "")}</textarea>
    </fieldset>
    <div class="brief-feedback-footer">
      <button class="secondary-button" type="submit">Save feedback</button>
      ${feedback ? '<button class="secondary-button" type="button" data-cancel-feedback>Cancel</button>' : ""}
      <span role="status"></span>
    </div>
  </form>`;
}

function mountBriefFeedback(container, item, editing = false) {
  container.innerHTML = renderBriefFeedback(item, editing);
  const edit = container.querySelector("[data-edit-feedback]");
  edit?.addEventListener("click", () => {
    mountBriefFeedback(container, item, true);
    container.querySelector('input[name="useful"]:checked')?.focus();
  });
  container.querySelector("[data-cancel-feedback]")?.addEventListener("click", () => {
    mountBriefFeedback(container, item);
    container.querySelector("[data-edit-feedback]")?.focus();
  });
  container.querySelector("form")?.addEventListener("submit", (event) => saveBriefFeedback(event, item, container));
}

async function saveBriefFeedback(event, item, container) {
  event.preventDefault();
  const form = event.currentTarget;
  const inputs = new FormData(form);
  const fields = form.querySelector("fieldset");
  const button = form.querySelector("button[type=submit]");
  const cancel = form.querySelector("[data-cancel-feedback]");
  const status = form.querySelector('[role="status"]');
  fields.disabled = button.disabled = true;
  if (cancel) cancel.disabled = true;
  status.textContent = "Saving feedback…";
  try {
    const feedback = await api(`/cases/${item.case_id}/brief/feedback`, {
      method: "PUT",
      body: JSON.stringify({ brief_version: item.brief_feedback_version,
        useful: inputs.get("useful") === "true", note: inputs.get("note") }),
    });
    item.brief_feedback = feedback;
    if (state.selected === item) {
      mountBriefFeedback(container, item);
      container.querySelector("[data-edit-feedback]")?.focus();
    }
    if (state.view === "brief-reviews") void loadBriefReviews();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    fields.disabled = button.disabled = false;
    if (cancel) cancel.disabled = false;
  }
}

function renderDecisionBreakdown(rows) {
  const counts = new Map((rows || []).map((row) => [`${row.risk_level}:${row.action}`, Number(row.decision_count) || 0]));
  $("#dashboard-decision-breakdown").innerHTML = riskGroups.map(({ risk, label }) => {
    const values = decisionSlices.map((slice) => counts.get(`${risk}:${slice.action}`) || 0);
    const total = values.reduce((sum, value) => sum + value, 0);
    let accumulated = 0;
    const segments = values.map((value, index) => {
      const start = accumulated;
      accumulated += total ? value / total * 100 : 0;
      return `${decisionSlices[index].color} ${start}% ${accumulated}%`;
    });
    const gradient = total ? `conic-gradient(${segments.join(", ")})` : "#edf1f6";
    const legend = decisionSlices.map((slice, index) => {
      const percentage = total ? values[index] / total * 100 : 0;
      return `<li><i class="legend-swatch" style="background:${slice.color}"></i><span>${slice.label}</span><b>${percentage.toLocaleString("en-US", { maximumFractionDigits: 1 })}%</b></li>`;
    }).join("");
    return `<article class="risk-breakdown-card"><h4>${label}</h4><p>Decisions by predicted risk level</p><div class="risk-breakdown-content"><div class="decision-donut" style="background:${gradient}" role="img" aria-label="${label}: ${total} decisions"><span class="decision-donut-center">${total.toLocaleString("en-US")}<small>decisions</small></span></div><ul class="decision-legend">${legend}</ul></div></article>`;
  }).join("");
}
function validationIssueLabel(message) {
  const normalized = String(message || "").toLowerCase();
  if (normalized.includes("field required") || normalized.includes("missing")) return "Missing value";
  if (/greater.?than|less.?than|out of range/.test(normalized)) return "Out of range";
  if (normalized.includes("valid") || normalized.includes("input should")) return "Invalid format";
  return "Invalid value";
}
function renderSignalHealth(data = {}) {
  const featureNames = {
    amt: "Transaction Amount",
    transaction_hour: "Transaction Hour",
    hour_of_day: "Transaction Hour",
    category: "Transaction Category",
    sum_amt_24h: "Spend Total · 24h",
    avg_amt_7d: "Average Spend · 7 days",
    trans_count_24h: "Transaction Count · 24h",
    trans_count_7d: "Transaction Count · 7 days",
    customer_merchant_distance_km: "Distance to Merchant",
  };
  const validationFieldNames = {
    amt: "Transaction Amount",
  };
  const formatter = new Intl.NumberFormat("en-US");
  const features = data.top_features || [];
  $("#dashboard-top-features").innerHTML = features.length
    ? features.map((item, index) => {
      const impact = Number(item.average_impact);
      const impactLabel = Number.isFinite(impact)
        ? impact.toLocaleString("en-US", { maximumFractionDigits: 3 })
        : "—";
      const label = featureNames[item.feature] || titleCase(item.feature || "Model feature");
      return `<article class="signal-feature-card">
        <span class="signal-rank">${String(index + 1).padStart(2, "0")}</span>
        <div class="signal-feature-copy"><b>${escapeHtml(label)}</b><small>Average impact · ${impactLabel}</small></div>
        <span class="signal-feature-count">${formatter.format(Number(item.occurrences) || 0)}<small>occurrences</small></span>
      </article>`;
    }).join("")
    : `<p class="signal-health-empty">No model signals to summarize in the last 24 hours.</p>`;

  const issues = data.validation_issues || [];
  $("#dashboard-validation-issues").innerHTML = issues.length
    ? issues.map((item) => `<article class="signal-issue-card">
        <span class="signal-issue-mark" aria-hidden="true">!</span>
        <div class="signal-issue-copy"><b>${escapeHtml(validationFieldNames[item.field] || titleCase(item.field || "Data field"))}</b><small>${validationIssueLabel(item.message)}</small></div>
        <strong>${formatter.format(Number(item.occurrences) || 0)}</strong>
      </article>`).join("")
    : `<p class="signal-health-empty">No input validation issues in the last 24 hours.</p>`;

  const deadQueueLabels = {
    ml_jobs: "Scoring",
    case_events: "Case updates",
    llm_jobs: "Brief generation",
  };
  const deadQueues = data.dead_letters || [];
  const deadCount = deadQueues.reduce((total, item) => total + (Number(item.count) || 0), 0);
  const unscored = Number(data.unscored_last_24h) || 0;
  $("#dashboard-queue-health").innerHTML = `
    <div class="signal-queue-total"><div><small>Unscored · last 24h</small><strong>${formatter.format(unscored)}</strong></div>
      <span class="${deadCount ? "queue-attention" : "queue-healthy"}">${deadCount ? `${formatter.format(deadCount)} jobs need attention` : "Queues clear"}</span>
    </div>
    <div class="signal-queue-breakdown">${deadQueues.map((item) => {
      const label = deadQueueLabels[item.queue] || titleCase(item.queue);
      return `<div><span>${escapeHtml(label)}</span><b>${formatter.format(Number(item.count) || 0)}</b></div>`;
    }).join("")}</div>`;
}
function renderSimulatorChart() {
  const host = $("#dashboard-simulator-chart");
  if (!state.simulatorHistory.length) {
    host.innerHTML = `<p class="chart-empty">No simulator data is available yet.</p>`;
    return;
  }
  const width = 760;
  const height = 230;
  const left = 54;
  const right = 720;
  const top = 18;
  const bottom = 178;
  const plotWidth = right - left;
  const plotHeight = bottom - top;
  const now = Date.now();
  const windowStart = now - SIMULATOR_CHART_WINDOW_SECONDS * 1000;
  const rows = state.simulatorHistory.filter((sample) => sample.timestamp >= windowStart);
  if (!rows.length) {
    host.innerHTML = `<p class="chart-empty">Waiting for simulator data...</p>`;
    return;
  }
  const start = Math.max(windowStart, rows[0].timestamp);
  const duration = Math.max(1000, now - start);
  const maxRate = Math.max(1, ...rows.map((sample) => sample.total));
  const getX = (sample) => left + Math.max(0, Math.min(1, (sample.timestamp - start) / duration)) * plotWidth;
  const getY = (value) => bottom - Math.max(0, Math.min(1, value / maxRate)) * plotHeight;
  const grid = Array.from({ length: 5 }, (_, index) => {
    const y = top + plotHeight * index / 4;
    const rate = (maxRate * (4 - index) / 4).toLocaleString("en-US", { maximumFractionDigits: 1 });
    return `<line class="simulator-chart-gridline" x1="${left}" y1="${y}" x2="${right}" y2="${y}"></line><text class="simulator-chart-axis" x="${left - 8}" y="${y + 3}" text-anchor="end">${rate}</text>`;
  }).join("");
  const points = rows.map((sample) => ({ x: getX(sample), y: getY(sample.total) }));
  const totalPath = points.reduce((path, point, index) => {
    if (index === 0) return `M${point.x.toFixed(1)},${point.y.toFixed(1)}`;
    const previous = points[index - 1];
    const beforePrevious = points[Math.max(0, index - 2)];
    const next = points[Math.min(points.length - 1, index + 1)];
    const control1X = previous.x + (point.x - beforePrevious.x) / 6;
    const control1Y = previous.y + (point.y - beforePrevious.y) / 6;
    const control2X = point.x - (next.x - previous.x) / 6;
    const control2Y = point.y - (next.y - previous.y) / 6;
    return `${path} C${control1X.toFixed(1)},${control1Y.toFixed(1)} ${control2X.toFixed(1)},${control2Y.toFixed(1)} ${point.x.toFixed(1)},${point.y.toFixed(1)}`;
  }, "");
  const areaPath = `${totalPath} L${right},${bottom} L${left},${bottom} Z`;
  const timeLabels = Array.from({ length: 5 }, (_, index) => {
    const timestamp = new Date(start + duration * index / 4);
    const secondsAgo = duration * (4 - index) / 4000;
    const label = index === 4
      ? "Now"
      : duration < 60_000
        ? `${secondsAgo.toLocaleString("en-US", { maximumFractionDigits: 1 })}s ago`
        : timestamp.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const x = left + plotWidth * index / 4;
    return `<text class="simulator-chart-axis" x="${x}" y="${bottom + 20}" text-anchor="${index === 0 ? "start" : index === 4 ? "end" : "middle"}">${label}</text>`;
  }).join("");
  const hitTargets = rows.map((sample, index) => {
    const x = getX(sample).toFixed(1);
    const y = getY(sample.total).toFixed(1);
    const rate = sample.total.toLocaleString("en-US", { maximumFractionDigits: 1 });
    const time = new Date(sample.timestamp).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    return `<circle class="simulator-chart-point" data-index="${index}" cx="${x}" cy="${y}" r="9" tabindex="0" role="button" aria-label="${rate} cases per second at ${time}"></circle><circle class="simulator-chart-active-point" data-index="${index}" cx="${x}" cy="${y}" r="0"></circle>`;
  }).join("");
  host.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="group" aria-label="Interactive total cases per second chart over the last 5 minutes"><defs><linearGradient id="simulator-total-gradient" x1="0" x2="1"><stop offset="0%" stop-color="#d94f67"></stop><stop offset="100%" stop-color="#f5f5f6"></stop></linearGradient><linearGradient id="simulator-area-gradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#d94f67" stop-opacity=".16"></stop><stop offset="100%" stop-color="#d94f67" stop-opacity="0"></stop></linearGradient></defs><text class="simulator-chart-axis-title" x="${left}" y="11">Cases / sec</text>${grid}<path class="simulator-chart-total-fill" d="${areaPath}"></path><path class="simulator-chart-total" d="${totalPath}"></path>${hitTargets}${timeLabels}</svg><div class="simulator-chart-tooltip" role="tooltip" aria-live="polite"></div>`;
  const svg = host.querySelector("svg");
  const tooltip = host.querySelector(".simulator-chart-tooltip");
  const markers = svg.querySelectorAll(".simulator-chart-active-point");
  const slices = [
    { key: "low", label: "Low", color: "#22a06b" },
    { key: "medium", label: "Medium", color: "#e5ad2f" },
    { key: "high", label: "High", color: "#e5484d" },
  ];
  const hideTooltip = () => {
    tooltip.classList.remove("visible");
    markers.forEach((marker) => marker.setAttribute("r", "0"));
  };
  const showTooltip = (index) => {
    const sample = rows[index];
    const values = slices.map((slice) => Math.max(0, Number(sample[slice.key]) || 0));
    const riskTotal = values.reduce((sum, value) => sum + value, 0);
    const segments = [];
    let accumulated = 0;
    values.forEach((value, sliceIndex) => {
        if (!riskTotal || !value) return;
        const startAngle = accumulated / riskTotal * 100;
        accumulated += value;
        const endAngle = accumulated / riskTotal * 100;
        segments.push(`${slices[sliceIndex].color} ${startAngle}% ${endAngle}%`);
    });
    const pie = segments.length ? `conic-gradient(${segments.join(", ")})` : "#edf1f6";
    const legend = slices.map((slice, sliceIndex) => {
        const percentage = riskTotal ? values[sliceIndex] / riskTotal * 100 : 0;
        const value = values[sliceIndex].toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
        return `<li><span><i style="background:${slice.color}"></i>${slice.label}</span><strong>${value}<small>${percentage.toLocaleString("en-US", { maximumFractionDigits: 1 })}%</small></strong></li>`;
    }).join("");
    const total = sample.total.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const time = new Date(sample.timestamp).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    tooltip.innerHTML = `<div class="simulator-tooltip-pie" style="background:${pie}" role="img" aria-label="Low ${values[0]}, Medium ${values[1]}, High ${values[2]} cases per second"></div><div class="simulator-tooltip-details"><span class="simulator-tooltip-time">${time}</span><strong>${total}<small>cases / sec</small></strong><ul>${legend}</ul></div>`;
    tooltip.classList.add("visible");
    markers.forEach((marker, markerIndex) => marker.setAttribute("r", markerIndex === index ? "4" : "0"));
    const svgRect = svg.getBoundingClientRect();
    const hostRect = host.getBoundingClientRect();
    const scaleX = svgRect.width / width;
    const scaleY = svgRect.height / height;
    const x = svgRect.left - hostRect.left + host.scrollLeft + points[index].x * scaleX;
    const y = points[index].y * scaleY;
    const tooltipWidth = tooltip.offsetWidth;
    const tooltipHeight = tooltip.offsetHeight;
    const minLeft = host.scrollLeft + 8;
    const maxLeft = Math.max(minLeft, host.scrollLeft + host.clientWidth - tooltipWidth - 8);
    const maxTop = Math.max(8, host.clientHeight - tooltipHeight - 8);
    tooltip.style.left = `${Math.max(minLeft, Math.min(maxLeft, x - tooltipWidth / 2))}px`;
    tooltip.style.top = `${Math.max(8, Math.min(maxTop, y > tooltipHeight + 22 ? y - tooltipHeight - 14 : y + 14))}px`;
  };
  svg.querySelectorAll(".simulator-chart-point").forEach((marker) => {
    const index = Number(marker.dataset.index);
    marker.addEventListener("pointerenter", () => showTooltip(index));
    marker.addEventListener("pointerleave", hideTooltip);
    marker.addEventListener("focus", () => showTooltip(index));
    marker.addEventListener("click", () => showTooltip(index));
  });
  svg.addEventListener("pointerleave", hideTooltip);
  svg.addEventListener("focusout", (event) => {
    if (!svg.contains(event.relatedTarget)) hideTooltip();
  });
}
const ML_CHART_SERIES = [
  { key: "latency_p95_ms", id: "latency", title: "P95 inference latency", unit: "ms", digits: 0, color: "#d94f67" },
  { key: "throughput_rps", id: "throughput", title: "Throughput", unit: "requests / sec", digits: 1, color: "#6474c9" },
];
function smoothPath(points, floorY = Infinity) {
  return points.reduce((path, point, index) => {
    if (index === 0) return `M${point.x.toFixed(1)},${point.y.toFixed(1)}`;
    const previous = points[index - 1];
    const beforePrevious = points[Math.max(0, index - 2)];
    const next = points[Math.min(points.length - 1, index + 1)];
    const c1x = previous.x + (point.x - beforePrevious.x) / 6;
    const c1y = Math.min(floorY, previous.y + (point.y - beforePrevious.y) / 6);
    const c2x = point.x - (next.x - previous.x) / 6;
    const c2y = Math.min(floorY, point.y - (next.y - previous.y) / 6);
    return `${path} C${c1x.toFixed(1)},${c1y.toFixed(1)} ${c2x.toFixed(1)},${c2y.toFixed(1)} ${point.x.toFixed(1)},${point.y.toFixed(1)}`;
  }, "");
}
// One series per chart, drawn like "Cases per Second": smooth line over a soft area, hover tooltip.
function renderMlSeriesChart(host, series, rows, windowMinutes, stepSeconds) {
  const width = 760;
  const height = 190;
  const left = 54;
  const right = 720;
  const top = 26;
  const bottom = 152;
  const plotWidth = right - left;
  const plotHeight = bottom - top;
  const end = Date.now() / 1000;
  const start = end - windowMinutes * 60;
  const format = (value) => Number(value).toLocaleString("en-US", { maximumFractionDigits: series.digits });
  // Prometheus returns no latency point for a step where nothing was scored; plot those
  // steps as 0 so the line stays continuous over the whole window.
  const byStep = new Map(rows.map((point) => [Math.round(Number(point.timestamp) / stepSeconds), Number(point.value)]));
  const anchor = rows.length ? Number(rows[0].timestamp) : end;
  const first = anchor - Math.floor((anchor - start) / stepSeconds) * stepSeconds;
  rows = [];
  for (let timestamp = first; timestamp <= end + 1; timestamp += stepSeconds) {
    rows.push({ timestamp, value: byStep.get(Math.round(timestamp / stepSeconds)) ?? 0 });
  }
  const maxValue = Math.max(series.digits ? 1 : 10, ...rows.map((point) => Number(point.value))) * 1.1;
  const points = rows.map((point) => ({
    x: left + Math.max(0, Math.min(1, (Number(point.timestamp) - start) / (end - start))) * plotWidth,
    y: bottom - Math.max(0, Math.min(1, Number(point.value) / maxValue)) * plotHeight,
    timestamp: Number(point.timestamp),
    value: Number(point.value),
  }));
  const line = smoothPath(points, bottom);   // never dip below the 0 axis
  const lines = [line];
  const areas = [`${line} L${points[points.length - 1].x.toFixed(1)},${bottom} L${points[0].x.toFixed(1)},${bottom} Z`];
  const grid = Array.from({ length: 4 }, (_, index) => {
    const y = top + plotHeight * index / 3;
    return `<line class="simulator-chart-gridline" x1="${left}" y1="${y}" x2="${right}" y2="${y}"></line><text class="simulator-chart-axis" x="${left - 8}" y="${y + 3}" text-anchor="end">${format(maxValue * (3 - index) / 3)}</text>`;
  }).join("");
  const timeLabels = Array.from({ length: 5 }, (_, index) => {
    const label = index === 4 ? "Now" : new Date((start + (end - start) * index / 4) * 1000).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" });
    return `<text class="simulator-chart-axis" x="${left + plotWidth * index / 4}" y="${bottom + 20}" text-anchor="${index === 0 ? "start" : index === 4 ? "end" : "middle"}">${label}</text>`;
  }).join("");
  const targets = points.map((point, index) => `<circle class="simulator-chart-point" data-index="${index}" cx="${point.x.toFixed(1)}" cy="${point.y.toFixed(1)}" r="9" tabindex="0" role="button" aria-label="${format(point.value)} ${series.unit}"></circle><circle class="simulator-chart-active-point ml-chart-active-${series.id}" data-index="${index}" cx="${point.x.toFixed(1)}" cy="${point.y.toFixed(1)}" r="0"></circle>`).join("");
  const id = `ml-${series.id}`;
  host.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="group" aria-label="${series.title} over the last ${windowMinutes} minutes"><defs><linearGradient id="${id}-line" x1="0" x2="1"><stop offset="0%" stop-color="${series.color}" stop-opacity=".55"></stop><stop offset="100%" stop-color="${series.color}"></stop></linearGradient><linearGradient id="${id}-area" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${series.color}" stop-opacity=".16"></stop><stop offset="100%" stop-color="${series.color}" stop-opacity="0"></stop></linearGradient></defs><text class="simulator-chart-axis-title" x="${left}" y="12">${series.title} · ${series.unit}</text>${grid}${areas.map((d) => `<path d="${d}" fill="url(#${id}-area)"></path>`).join("")}${lines.map((d) => `<path class="ml-chart-line" d="${d}" stroke="url(#${id}-line)"></path>`).join("")}${targets}${timeLabels}</svg><div class="simulator-chart-tooltip ml-chart-tooltip" role="tooltip" aria-live="polite"></div>`;
  const svg = host.querySelector("svg");
  const tooltip = host.querySelector(".ml-chart-tooltip");
  const markers = svg.querySelectorAll(".simulator-chart-active-point");
  const hide = () => {
    tooltip.classList.remove("visible");
    markers.forEach((marker) => marker.setAttribute("r", "0"));
  };
  const show = (index) => {
    const point = points[index];
    const time = new Date(point.timestamp * 1000).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" });
    tooltip.innerHTML = `<div class="simulator-tooltip-details"><span class="simulator-tooltip-time">${time}</span><strong>${format(point.value)}<small>${series.unit}</small></strong></div>`;
    tooltip.classList.add("visible");
    markers.forEach((marker, markerIndex) => marker.setAttribute("r", markerIndex === index ? "4" : "0"));
    const svgRect = svg.getBoundingClientRect();
    const hostRect = host.getBoundingClientRect();
    const x = svgRect.left - hostRect.left + host.scrollLeft + point.x * svgRect.width / width;
    const y = point.y * svgRect.height / height;
    const minLeft = host.scrollLeft + 8;
    const maxLeft = Math.max(minLeft, host.scrollLeft + host.clientWidth - tooltip.offsetWidth - 8);
    tooltip.style.left = `${Math.max(minLeft, Math.min(maxLeft, x - tooltip.offsetWidth / 2))}px`;
    tooltip.style.top = `${Math.max(4, y > tooltip.offsetHeight + 18 ? y - tooltip.offsetHeight - 12 : y + 12)}px`;
  };
  svg.querySelectorAll(".simulator-chart-point").forEach((marker) => {
    const index = Number(marker.dataset.index);
    marker.addEventListener("pointerenter", () => show(index));
    marker.addEventListener("pointerleave", hide);
    marker.addEventListener("focus", () => show(index));
    marker.addEventListener("click", () => show(index));
  });
  svg.addEventListener("pointerleave", hide);
  svg.addEventListener("focusout", (event) => {
    if (!svg.contains(event.relatedTarget)) hide();
  });
}
function renderMlOperationsChart(metrics) {
  const host = $("#dashboard-ml-operations-chart");
  // Charts refresh every few seconds; do not redraw under the pointer, which would
  // close the tooltip the user is reading. The next refresh after leaving redraws.
  if (host.matches(":hover") && host.querySelector("svg")) return;
  const windowMinutes = Number(metrics.chart_minutes) || Number(metrics.window_minutes) || 15;
  const valid = (point) => Number.isFinite(Number(point.timestamp)) && Number.isFinite(Number(point.value));
  host.innerHTML = ML_CHART_SERIES.map((series) => `<div class="ml-series-chart" data-series="${series.id}"></div>`).join("");
  ML_CHART_SERIES.forEach((series) => {
    const step = Number(metrics.step_seconds) || Math.max(15, windowMinutes);
    renderMlSeriesChart(host.querySelector(`[data-series="${series.id}"]`), series, (metrics[series.key] || []).filter(valid), windowMinutes, step);
  });
}
function renderProcessingLatency(metrics) {
  const p95 = Number(metrics.processing_p95_ms);
  const scored = Number(metrics.processing_scored) || 0;
  const hasValue = metrics.processing_p95_ms !== null && metrics.processing_p95_ms !== undefined && Number.isFinite(p95) && scored > 0;
  const value = $("#ml-operations-p95");
  value.textContent = hasValue ? `${p95.toLocaleString("en-US", { maximumFractionDigits: 0 })} ms` : "—";
  value.classList.toggle("over-target", hasValue && p95 > 500);
  $("#ml-operations-p95-subtitle").textContent = hasValue
    ? `Core processing target: ≤ 500 ms · ${scored.toLocaleString("en-US")} scored transactions`
    : "Core processing target: ≤ 500 ms · no scored transactions in the last 60 minutes";
}
// Latency/throughput charts follow live traffic like "Cases per Second".
const ML_OPERATIONS_REFRESH_MS = 5000;
async function loadMlOperations(force = false) {
  const panel = state.monitoring;
  if (panel.mlOperationsLoading) return;
  if (!force && Date.now() - panel.mlOperationsLoadedAt < ML_OPERATIONS_REFRESH_MS) return;
  panel.mlOperationsLoading = true;
  try {
    const metrics = await api("/cases/analytics/ml-operations?window_minutes=60&chart_minutes=15");
    if (state.view === "admin-monitoring") {
      renderProcessingLatency(metrics);
      renderMlOperationsChart(metrics);
    }
  } catch (error) {
    if (state.view === "admin-monitoring") {
      $("#dashboard-ml-operations-chart").innerHTML = `<p class="chart-empty">Unable to load model metrics: ${escapeHtml(error.message)}</p>`;
      showToast(error.message);
    }
  } finally {
    panel.mlOperationsLoadedAt = Date.now();
    panel.mlOperationsLoading = false;
  }
}
const MONITORING_REFRESH_MS = 60000;
const DRIFT_STATUS_LABELS = {
  stable: "Stable",
  moderate: "Moderate drift",
  significant: "Significant drift",
  insufficient_data: "Not enough data",
};
function driftPercent(value, digits = 2) {
  const number = Number(value);
  return value === null || value === undefined || !Number.isFinite(number)
    ? "—"
    : `${(number * 100).toLocaleString("en-US", { maximumFractionDigits: digits })}%`;
}
function driftPill(status) {
  const key = DRIFT_STATUS_LABELS[status] ? status : "insufficient_data";
  return `<span class="drift-pill drift-${key}">${DRIFT_STATUS_LABELS[key]}</span>`;
}
// prefix "dashboard" = admin System Monitoring, "overview" = Risk Lead overview.
function renderDrift(report, prefix = "dashboard") {
  const formatter = new Intl.NumberFormat("en-US");
  const status = report.overall_status || "insufficient_data";
  const badge = $(`#${prefix}-drift-status`);
  badge.className = `drift-status drift-${DRIFT_STATUS_LABELS[status] ? status : "insufficient_data"}`;
  badge.textContent = DRIFT_STATUS_LABELS[status] || DRIFT_STATUS_LABELS.insufficient_data;
  const scope = report.window || {};
  const minRows = Number(report.thresholds?.min_rows) || 200;
  if (!Number(scope.scored_rows)) {
    $(`#${prefix}-drift`).innerHTML = `<p class="dashboard-empty">No scored transactions yet. Drift is reported once at least ${formatter.format(minRows)} transactions are scored.</p>`;
    return;
  }
  const score = report.score || {};
  const review = report.review_rate || {};
  const quality = report.data_quality || {};
  const psi = (value) => (value === null || value === undefined ? "—" : Number(value).toLocaleString("en-US", { maximumFractionDigits: 3 }));
  const shift = (item) => item?.top_shift
    ? `Largest change: ${escapeHtml(item.top_shift.bin)} · ${driftPercent(item.top_shift.expected, 1)} → ${driftPercent(item.top_shift.actual, 1)}`
    : "";
  const features = [...(report.features || [])]
    .sort((left, right) => (Number(right.psi) || 0) - (Number(left.psi) || 0))
    .slice(0, 8)
    .map((item) => {
    const width = Math.min(100, (Number(item.psi) || 0) / 0.5 * 100);
    return `<article class="drift-feature">
      <div class="drift-feature-copy"><b>${escapeHtml(item.label || item.feature)}</b><small>${shift(item)}${Number(item.missing_rate) > 0 ? ` · missing ${driftPercent(item.missing_rate, 1)}` : ""}</small></div>
      <span class="drift-bar" aria-hidden="true"><i class="drift-${escapeHtml(item.status)}" style="width:${width.toFixed(1)}%"></i></span>
      <strong title="Population Stability Index">${psi(item.psi)}</strong>${driftPill(item.status)}
    </article>`;
  }).join("");
  const coverage = report.coverage || {};
  const coverageNote = coverage.sufficient === false
    ? `<p class="drift-coverage-note">The window covers only ${escapeHtml(Number(coverage.hours || 0).toLocaleString("en-US", { maximumFractionDigits: 1 }))} h of transaction time. Drift is judged once it covers at least ${escapeHtml(String(coverage.min_hours || 24))} h, because a few hours of traffic never matches a full-day baseline (hour of day, category mix). PSI values below are indicative only.</p>`
    : "";
  $(`#${prefix}-drift`).innerHTML = `
    ${coverageNote}
    <div class="drift-summary">
      <div><small>Score distribution (PSI)</small><strong>${psi(score.psi)}</strong>${driftPill(score.status)}</div>
      <div><small>Review rate · expected → live</small><strong>${driftPercent(review.expected_rate)} → ${driftPercent(review.actual_rate)}</strong><span>Medium + High share of scored traffic</span></div>
      <div><small>Unscored inputs</small><strong>${driftPercent(quality.unscored_rate)}</strong><span>${formatter.format(Number(quality.unscored) || 0)} of ${formatter.format(Number(quality.rows) || 0)} recent transactions</span></div>
      <div><small>Window</small><strong>${formatter.format(Number(scope.scored_rows) || 0)}</strong><span>scored rows · model ${escapeHtml(report.model_version || "—")}</span></div>
    </div>
    <div class="drift-feature-list">${features || `<p class="dashboard-empty">No monitored features.</p>`}</div>
    <p class="drift-footnote">PSI &lt; 0.10 stable · 0.10–0.25 moderate · ≥ 0.25 significant. Baseline: ${escapeHtml(report.baseline?.reference || "validation")} split (${formatter.format(Number(report.baseline?.rows) || 0)} rows). Calendar fields are not monitored because a short window always covers only a few days.</p>`;
}
async function loadMonitoringPanel(name, render, errorLabel, force) {
  const panel = state.monitoring[name];
  if (panel.loading || (!force && Date.now() - panel.loadedAt < MONITORING_REFRESH_MS)) return;
  panel.loading = true;
  try {
    const report = await api(`/monitoring/${name}`);
    if (state.view === "admin-monitoring") render(report);
    else if (state.view === "dashboard" && name === "drift") render(report, "overview");
  } catch (error) {
    const prefix = state.view === "admin-monitoring" ? "dashboard" : state.view === "dashboard" && name === "drift" ? "overview" : null;
    if (prefix) {
      const badge = $(`#${prefix}-${name}-status`);
      badge.className = "drift-status drift-insufficient_data";
      badge.textContent = "Unavailable";
      $(`#${prefix}-${name}`).innerHTML = `<p class="dashboard-empty">${errorLabel}: ${escapeHtml(error.message)}</p>`;
    }
  } finally {
    panel.loadedAt = Date.now();
    panel.loading = false;
  }
}

function loadDrift(force = false) {
  return loadMonitoringPanel("drift", renderDrift, "Drift monitoring unavailable", force);
}
const PERFORMANCE_STATUS = {
  ok: ["stable", "On target"],
  below_target: ["significant", "Recall below target"],
  insufficient_labels: ["insufficient_data", "Not enough labels"],
};
function formatLag(seconds) {
  const value = Number(seconds);
  if (seconds === null || seconds === undefined || !Number.isFinite(value)) return "—";
  if (value < 120) return `${Math.round(value)} s`;
  if (value < 7200) return `${Math.round(value / 60)} min`;
  return `${(value / 3600).toLocaleString("en-US", { maximumFractionDigits: 1 })} h`;
}
function renderPerformance(report) {
  const formatter = new Intl.NumberFormat("en-US");
  const [tone, label] = PERFORMANCE_STATUS[report.status] || PERFORMANCE_STATUS.insufficient_labels;
  const badge = $("#dashboard-performance-status");
  badge.className = `drift-status drift-${tone}`;
  badge.textContent = label;
  const labels = report.labels || {};
  const routing = report.routing || {};
  const unscored = report.unscored || {};
  const count = (value) => formatter.format(Number(value) || 0);
  if (!Number(labels.labelled)) {
    $("#dashboard-performance").innerHTML = `<p class="dashboard-empty">No ground-truth labels yet · ${count(labels.pending)} scored transactions are waiting for theirs. Press “Send labels” to release the labels of the oldest ones, or run the CLI simulator with --label-delay-s.</p>`;
    return;
  }
  $("#dashboard-performance").innerHTML = `
    <div class="drift-summary">
      <div><small>Recall · Medium + High</small><strong>${driftPercent(routing.recall, 1)}</strong><span>${count(routing.true_positives)} of ${count(routing.frauds)} labelled frauds sent to review · target ${driftPercent(report.target_recall, 0)}</span></div>
      <div><small>Precision · Medium + High</small><strong>${driftPercent(routing.precision, 1)}</strong><span>${count(routing.false_positives)} false alerts · review rate ${driftPercent(routing.review_rate)}</span></div>
      <div><small>Missed frauds (routed Low)</small><strong>${count(routing.false_negatives)}</strong><span>High-risk recall ${driftPercent(routing.high_recall, 1)}${Number(unscored.frauds) ? ` · ${count(unscored.frauds)} unscored frauds sent to manual review` : ""}</span></div>
      <div><small>Labels arrived</small><strong>${driftPercent(labels.coverage, 1)}</strong><span>${count(labels.labelled)} labelled · ${count(labels.pending)} pending · lag p50 ${formatLag(labels.lag_seconds?.p50)}, p95 ${formatLag(labels.lag_seconds?.p95)}</span></div>
    </div>
    <p class="drift-footnote">Figures use the ${count(labels.evaluated)} most recently scored transactions that have a label. Labels are stored apart from scoring: the model and the LLM never see them. Recall is only judged once at least ${count(report.min_labelled_frauds)} labelled frauds are in the window. “Send labels” releases the oldest unlabelled transactions in time order until 100 frauds are covered; legit ones in that period are labelled too so false alerts can be counted.</p>`;
}
function loadPerformance(force = false) {
  return loadMonitoringPanel("performance", renderPerformance, "Label monitoring unavailable", force);
}
async function releaseLabels() {
  const button = $("#release-labels");
  button.disabled = true;
  try {
    const result = await api("/demo/labels", { method: "POST", body: JSON.stringify({ frauds: 100 }) });
    const formatter = new Intl.NumberFormat("en-US");
    const day = (value) => (value ? new Date(value).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) : "—");
    if (!result.labelled) {
      showToast("No scored simulator transactions are waiting for a label. Run the simulator first.");
    } else {
      showToast(`Released ${formatter.format(result.labelled)} labels (${formatter.format(result.frauds)} frauds) for transactions ${day(result.from)} → ${day(result.to)} UTC${result.exhausted ? " · all scored transactions now have a label" : ""}`);
    }
    await loadPerformance(true);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}
// The four headline KPIs; prefix "dashboard" = Risk Overview, "monitoring" = System Monitoring.
function renderOperationsKpis(summary, prefix) {
  const total = Number(summary.total_scored) || 0;
  const high = Number(summary.high_open) || 0;
  const medium = Number(summary.medium_open) || 0;
  const formatter = new Intl.NumberFormat("en-US");
  $(`#${prefix}-total`).textContent = formatter.format(total);
  $(`#${prefix}-total-subtitle`).textContent = `${formatter.format(Number(summary.scored_last_hour) || 0)} transactions in the last 60 minutes`;
  $(`#${prefix}-high`).textContent = formatter.format(high);
  $(`#${prefix}-high-subtitle`).textContent = `${formatter.format(Number(summary.high_open_last_hour) || 0)} new cases in the last 60 minutes`;
  $(`#${prefix}-medium`).textContent = formatter.format(medium);
  $(`#${prefix}-medium-subtitle`).textContent = "Open medium-risk cases awaiting review";
  $(`#${prefix}-review-rate`).textContent = total
    ? `${((high + medium) / total * 100).toLocaleString("en-US", { maximumFractionDigits: 2 })}%`
    : "—";
}
const OPERATIONS_KPI_REFRESH_MS = 10000;
async function loadOperationsKpis(force = false) {
  const panel = state.monitoring;
  if (panel.kpisLoading) return;
  if (!force && Date.now() - panel.kpisLoadedAt < OPERATIONS_KPI_REFRESH_MS) return;
  panel.kpisLoading = true;
  try {
    const data = await api("/cases/analytics/operations-summary");
    if (state.view === "admin-monitoring") renderOperationsKpis(data.summary || {}, "monitoring");
  } catch (error) {
    if (state.view === "admin-monitoring") showToast(error.message);
  } finally {
    panel.kpisLoadedAt = Date.now();
    panel.kpisLoading = false;
  }
}
function renderDashboard(data) {
  const summary = data.summary || {};
  const high = Number(summary.high_open) || 0;
  const medium = Number(summary.medium_open) || 0;
  const formatter = new Intl.NumberFormat("en-US");
  renderOperationsKpis(summary, "dashboard");
  const reviewCount = Number(summary.open_count ?? high + medium) || 0;
  const navCount = $("#review-nav-count");
  navCount.textContent = formatter.format(reviewCount);
  navCount.classList.toggle("hidden", reviewCount === 0);
  if (state.user?.role === "risk_lead") {
    renderDecisionBreakdown(data.decision_breakdown || []);
    void loadDrift(!$("#overview-drift .drift-summary"));
  }

  const cases = data.recent_cases || [];
  $("#dashboard-recent-cases").innerHTML = cases.length
    ? cases.map((item) => {
      const amount = item.amount !== null && item.amount !== undefined && item.amount !== ""
        ? Number(item.amount).toLocaleString("en-US", { maximumFractionDigits: 2 })
        : "Unknown amount";
      const riskLabel = item.risk_level === "HIGH" ? "High risk" : item.risk_level === "MEDIUM" ? "Medium risk" : "Low risk";
      return `<button class="dashboard-case-row" type="button" data-dashboard-case-id="${escapeHtml(item.case_id)}">
        <span class="dashboard-case-risk risk-${riskClass(item.risk_level)}">${riskLabel}</span>
        <span class="dashboard-case-main">
          <b>${escapeHtml(item.merchant || "Unknown merchant")}</b>
          <small>${escapeHtml(amount)} · ${escapeHtml(String(item.txn_id || "").slice(0, 12))}…</small>
          ${renderProbabilityBar("dashboard-case-progress", item.calibrated_prob)}
        </span>
        <span class="dashboard-case-probability">${formatProbability(item.calibrated_prob)}</span>
        <span class="dashboard-case-arrow">⌄</span>
      </button>`;
    }).join("")
    : `<p class="dashboard-empty">There are no cases awaiting review.</p>`;
  document.querySelectorAll("[data-dashboard-case-id]").forEach((row) =>
    row.addEventListener("click", () => openDetail(row.dataset.dashboardCaseId))
  );
  $("#dashboard-updated").textContent = `Updated at ${new Date().toLocaleTimeString("en-US")} · Refreshes every 10 seconds`;
}
const SERVICE_STATUS_LABELS = {
  healthy: "Operational",
  degraded: "Degraded",
  unhealthy: "Unavailable",
  unknown: "Unknown",
};
function renderServiceHealth(data) {
  const status = SERVICE_STATUS_LABELS[data.status] ? data.status : "unknown";
  const badge = $("#dashboard-service-health-status");
  badge.className = `service-health-badge service-health-${status}`;
  badge.textContent = status === "healthy" ? "All systems operational"
    : status === "degraded" ? "Service issues detected"
      : status === "unhealthy" ? "Services unavailable" : "Status unknown";
  $("#dashboard-service-health").innerHTML = (data.services || []).map((service) => {
    const serviceStatus = SERVICE_STATUS_LABELS[service.status] ? service.status : "unknown";
    const instances = Number.isFinite(Number(service.instances_total))
      ? `${Number(service.instances_up) || 0}/${Number(service.instances_total)} instances`
      : "";
    return `<article class="service-health-item service-health-${serviceStatus}">
      <span class="service-health-dot" aria-hidden="true"></span>
      <div><b>${escapeHtml(service.label || service.name || "Service")}</b>
        <small>${SERVICE_STATUS_LABELS[serviceStatus]}${instances ? ` · ${instances}` : ""}</small>
      </div>
    </article>`;
  }).join("") || `<p class="dashboard-empty">No service health data is available.</p>`;
  $("#dashboard-service-health-updated").textContent = data.checked_at
    ? `Checked at ${new Date(data.checked_at).toLocaleTimeString(displayLocale())}`
    : "";
  const systemStatus = $(".system-status");
  if (systemStatus) {
    const labels = {
      healthy: "All systems operational",
      degraded: "System issues detected",
      unhealthy: "Services unavailable",
      unknown: "System status unknown",
    };
    systemStatus.querySelector("b").textContent = labels[status];
    systemStatus.querySelector("small").textContent = data.checked_at
      ? `Updated ${new Date(data.checked_at).toLocaleTimeString(displayLocale())}`
      : "Open System Monitoring";
  }
}
async function loadServiceHealth() {
  try {
    const data = await api("/monitoring/services");
    renderServiceHealth(data);
  } catch (error) {
    renderServiceHealth({
      status: "unknown",
      services: [],
    });
    $("#dashboard-service-health").innerHTML =
      `<p class="dashboard-empty">Service health could not be loaded: ${escapeHtml(error.message)}</p>`;
  }
}
async function loadAdminPipeline(force = false) {
  const panel = state.monitoring;
  if (panel.pipelineLoading || (!force && Date.now() - panel.pipelineLoadedAt < MONITORING_REFRESH_MS)) return;
  panel.pipelineLoading = true;
  try {
    renderSignalHealth(await api("/monitoring/pipeline"));
  } catch (error) {
    $("#dashboard-signal-health").innerHTML =
      `<p class="dashboard-empty">Pipeline monitoring unavailable: ${escapeHtml(error.message)}</p>`;
    showToast(error.message);
  } finally {
    panel.pipelineLoadedAt = Date.now();
    panel.pipelineLoading = false;
  }
}
async function loadAdminQueues(force = false) {
  const panel = state.monitoring;
  if (panel.queueLoading || (!force && Date.now() - panel.queueLoadedAt < 30000)) return;
  panel.queueLoading = true;
  try {
    const queues = await api("/admin/queues");
    const readyCounts = [queues.ml_jobs, queues.llm_jobs, queues.case_events];
    if (!readyCounts.every((count) => Number.isSafeInteger(count) && count >= 0)) {
      throw new Error("Invalid queue stats response");
    }
    $("#admin-queue-ml").textContent = queues.ml_jobs.toLocaleString("en-US");
    $("#admin-queue-llm").textContent = queues.llm_jobs.toLocaleString("en-US");
    $("#admin-queue-events").textContent = queues.case_events.toLocaleString("en-US");
  } catch (error) {
    $("#admin-queue-ml").textContent = "Unavailable";
    $("#admin-queue-llm").textContent = "Unavailable";
    $("#admin-queue-events").textContent = "Unavailable";
    showToast(error.message);
  } finally {
    panel.queueLoadedAt = Date.now();
    panel.queueLoading = false;
  }
}
async function loadAdminMonitoring(force = false) {
  const panel = state.monitoring;
  if (panel.adminLoading || (!force && Date.now() - panel.adminLoadedAt < 30000)) return;
  panel.adminLoading = true;
  try {
    await Promise.all([
      loadServiceHealth(),
      loadAdminPipeline(force),
      loadAdminQueues(force),
      loadMlOperations(force),
      loadOperationsKpis(force),
      loadDrift(force),
      loadPerformance(force),
    ]);
  } finally {
    panel.adminLoadedAt = Date.now();
    panel.adminLoading = false;
  }
}
async function loadDashboard() {
  if (state.dashboardLoading) {
    state.dashboardRefreshPending = true;
    return;
  }
  state.dashboardLoading = true;
  try {
    const data = await api("/cases/analytics/dashboard");
    if (state.view === "dashboard") renderDashboard(data);
  } catch (error) {
    if (state.view === "dashboard") {
      if (state.user?.role === "risk_lead") {
        $("#dashboard-decision-breakdown").innerHTML = `<p class="dashboard-empty">Unable to load overview data: ${escapeHtml(error.message)}</p>`;
      }
      showToast(error.message);
    }
  } finally {
    state.dashboardLoading = false;
    const refreshPending = state.dashboardRefreshPending;
    state.dashboardRefreshPending = false;
    if (refreshPending && state.token && state.view === "dashboard") void loadDashboard();
  }
}
function renderPagination(pageLabel, previousButton, nextButton) {
  const pageCount = Math.max(1, Math.ceil(state.total / state.pageSize));
  $(pageLabel).textContent = `${state.page + 1} / ${pageCount}`;
  $(previousButton).disabled = state.page === 0;
  $(nextButton).disabled = state.page + 1 >= pageCount;
}

function renderCases() {
  const query = $("#search-input").value.toLowerCase();
  const risk = $("#risk-filter").value;
  const status = $("#status-filter").value;
  const items = state.cases.filter((item) => (!risk || item.risk_level === risk) && (!status || item.status === status) && (!query || `${item.case_id} ${item.txn_id}`.toLowerCase().includes(query)));
  const first = state.total === 0 ? 0 : state.page * state.pageSize + 1;
  const last = Math.min((state.page + 1) * state.pageSize, state.total);
  $("#result-count").textContent = `${first}-${last} / ${state.total} case${state.total === 1 ? "" : "s"}`;
  $("#cases-body").innerHTML = items.length ? items.map((item) => {
    const date = item.created_at ? new Date(item.created_at).toLocaleDateString(displayLocale()) : "—";
    return `<tr data-case-id="${escapeHtml(item.case_id)}">
      <td><b class="case-id">#${escapeHtml(item.run_number ?? item.case_id)}</b><div class="txn">${escapeHtml(item.txn_id)}</div></td>
      <td><span class="risk risk-${riskClass(item.risk_level)}">${escapeHtml(titleCase(item.risk_level))}</span></td>
      <td>
        <span class="confidence">${formatProbability(item.calibrated_prob)}</span>
        ${renderProbabilityBar("confidence-bar", item.calibrated_prob)}
        <small class="score-caption">calibrated probability</small>
      </td>
      <td><span class="status status-${riskClass(item.status)}">${escapeHtml(statusLabel(item.status))}</span></td>
      <td>${date}</td>
      <td>${renderEvidence(item)}</td>
    </tr>`;
  }).join("") : `<tr><td colspan="6" class="empty">No cases match these filters.</td></tr>`;
  document.querySelectorAll("[data-case-id]").forEach((row) => row.addEventListener("click", () => openDetail(row.dataset.caseId)));
  renderPagination("#page-number", "#prev-page", "#next-page");
}

function dateInputBoundary(value, nextDay = false) {
  if (!value) return "";
  const date = new Date(`${value}T00:00:00`);
  if (nextDay) date.setDate(date.getDate() + 1);
  return date.toISOString();
}

async function loadCases() {
  const requestId = ++state.caseRequestId;
  const requestView = state.view;
  try {
    const offset = state.page * state.pageSize;
    const params = new URLSearchParams({
      limit: String(state.pageSize),
      offset: String(offset),
      sort: $("#sort-filter").value,
    });
    const filters = {
      risk_level: $("#risk-filter").value,
      status: $("#status-filter").value,
      score_band: $("#score-filter").value,
      received_from: dateInputBoundary($("#received-from-filter").value),
      received_before: dateInputBoundary($("#received-to-filter").value, true),
      evidence_status: $("#evidence-filter").value,
    };
    Object.entries(filters).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
    const path = state.view === "analytics"
      ? `/cases/analytics/transactions?${params}`
      : `/cases?${params}`;
    const result = await api(path);
    if (requestId !== state.caseRequestId || requestView !== state.view) return;
    state.cases = result.items || [];
    state.total = Number(result.total || 0);
    const navCount = $("#review-nav-count");
    navCount.textContent = new Intl.NumberFormat("en-US").format(Number(result.open_count) || 0);
    navCount.classList.toggle("hidden", !Number(result.open_count));
    $("#open-count").textContent = result.open_count ?? 0;
    $("#high-count").textContent = result.high_count ?? 0;
    $("#medium-count").textContent = result.medium_count ?? 0;
    renderDecisionSummary(result.decision_summary || {});
    renderCases();
  } catch (error) {
    if (requestId !== state.caseRequestId || requestView !== state.view) return;
    $("#cases-body").innerHTML = `<tr><td colspan="6" class="empty">Could not load cases: ${escapeHtml(error.message)}</td></tr>`;
    showToast(error.message);
  }
}
function renderClassifications() {
  const rows = state.classifications;
  const first = state.total === 0 ? 0 : state.page * state.pageSize + 1;
  const last = Math.min((state.page + 1) * state.pageSize, state.total);
  $("#classification-result-count").textContent = `${first}-${last} / ${state.total} manually reviewed`;
  $("#classifications-body").innerHTML = rows.length ? rows.map((item) => {
    const decisionTime = item.decided_at ? new Date(item.decided_at).toLocaleString(displayLocale()) : "—";
    const amount = item.amount === null ? "—" : Number(item.amount).toLocaleString(displayLocale(), { maximumFractionDigits: 2 });
    const merchant = item.merchant || item.category || "—";
    const location = [item.city, item.region].filter(Boolean).join(", ");
    const confidence = formatProbability(item.calibrated_prob);
    const locked = ["CLOSED", "CONFIRMED_SIMULATED"].includes(item.status);
    return `<tr data-case-id="${escapeHtml(item.case_id)}"><td><b class="case-id">#${escapeHtml(item.run_number ?? item.case_id)}</b><div class="txn">${escapeHtml(item.txn_id)}</div></td><td>${escapeHtml(merchant)}${location ? `<div class="txn">${escapeHtml(location)}</div>` : ""}</td><td><span class="risk risk-${riskClass(item.risk_level)}">${escapeHtml(titleCase(item.risk_level))} · ${confidence}</span></td><td><span class="decision-badge decision-${decisionClass(item.action)}">${escapeHtml(decisionLabel(item.action))}</span>${item.note ? `<div class="decision-note-preview">${escapeHtml(item.note)}</div>` : ""}</td><td>${escapeHtml(item.actor)}<div class="txn">${escapeHtml(titleCase(item.role))}</div></td><td>${amount}</td><td>${decisionTime}</td><td><button class="classification-edit" type="button" data-edit-case-id="${escapeHtml(item.case_id)}" ${locked ? "disabled title=\"This case is closed\"" : ""}>Edit</button></td></tr>`;
  }).join("") : `<tr><td colspan="8" class="empty">No manually classified transactions found.</td></tr>`;
  document.querySelectorAll("#classifications-body [data-case-id]").forEach((row) =>
    row.addEventListener("click", () => openDetail(row.dataset.caseId))
  );
  document.querySelectorAll("#classifications-body [data-edit-case-id]").forEach((button) =>
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      openDetail(button.dataset.editCaseId, true);
    })
  );
  renderPagination("#classification-page", "#classification-prev", "#classification-next");
}
async function loadClassifications() {
  const requestId = ++state.classificationRequestId;
  const params = new URLSearchParams({
    limit: String(state.pageSize),
    offset: String(state.page * state.pageSize),
    sort: $("#classification-sort-filter").value,
  });
  const decision = $("#classification-filter").value;
  const search = $("#classification-search").value.trim();
  const filters = {
    status: $("#classification-status-filter").value,
    stream: $("#classification-stream-filter").value,
    merchant_type: $("#classification-merchant-filter").value,
    score_band: $("#classification-score-filter").value,
  };
  if (decision) params.set("decision", decision);
  if (search) params.set("search", search);
  Object.entries(filters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  try {
    const result = await api(`/cases/classifications?${params}`);
    if (requestId !== state.classificationRequestId || state.view !== "classifications") return;
    state.classifications = result.items || [];
    state.total = Number(result.total || 0);
    renderDecisionSummary(result.decision_summary || {});
    renderClassifications();
  } catch (error) {
    if (requestId !== state.classificationRequestId || state.view !== "classifications") return;
    $("#classifications-body").innerHTML = `<tr><td colspan="8" class="empty">Could not load manual decisions: ${escapeHtml(error.message)}</td></tr>`;
    showToast(error.message);
  }
}
async function loadBriefReviews() {
  const requestId = ++state.briefReviewsRequestId;
  const useful = state.briefReviewsUseful;
  const offset = state.page * state.pageSize;
  const body = $("#brief-reviews-body");
  const count = $("#brief-reviews-count");
  for (const [id, selected] of [["#brief-reviews-useful", useful], ["#brief-reviews-not-useful", !useful]]) {
    $(id).classList.toggle("active", selected);
    $(id).setAttribute("aria-pressed", String(selected));
  }
  $("#brief-reviews-prev").disabled = $("#brief-reviews-next").disabled = true;
  body.innerHTML = `<tr><td colspan="6" class="loading">Loading reviews…</td></tr>`;
  count.textContent = "Loading reviews…";
  const params = new URLSearchParams({ useful: String(useful), limit: String(state.pageSize), offset: String(offset) });
  const isCurrent = () => requestId === state.briefReviewsRequestId && state.view === "brief-reviews" && state.token;
  try {
    const { items, useful_count, not_useful_count } = await api(`/cases/brief-reviews?${params}`);
    if (!isCurrent()) return;
    $("#brief-reviews-useful-count").textContent = `(${useful_count.toLocaleString()})`;
    $("#brief-reviews-not-useful-count").textContent = `(${not_useful_count.toLocaleString()})`;
    state.total = useful ? useful_count : not_useful_count;
    if (state.page > 0 && offset >= state.total) {
      state.page = Math.max(0, Math.ceil(state.total / state.pageSize) - 1);
      return loadBriefReviews();
    }
    body.innerHTML = items.length ? items.map((item) => {
      const caseNumber = escapeHtml(item.run_number ?? item.case_id);
      return `<tr>
        <td><b class="case-id">#${caseNumber}</b><div class="txn">${escapeHtml(item.txn_id)}</div>
          ${item.current_version ? "" : '<div class="txn">Previous brief version</div>'}</td>
        <td><span class="risk risk-${escapeHtml(riskClass(item.risk_level))}">${escapeHtml(titleCase(item.risk_level))}</span></td>
        <td>${escapeHtml(item.reviewer)}</td>
        <td>${escapeHtml(formatLocalTime(item.reviewed_at))}</td>
        <td class="brief-review-note">${escapeHtml(item.note || "—")}</td>
        <td><button class="secondary-button" type="button" data-reviewed-case="${escapeHtml(item.case_id)}" aria-label="Open case #${caseNumber}">Open case</button></td>
      </tr>`;
    }).join("") : `<tr><td colspan="6" class="empty">No ${useful ? "Useful" : "Not useful"} reviews yet.</td></tr>`;
    count.textContent = items.length ? `${offset + 1}–${offset + items.length} of ${state.total.toLocaleString()} reviews` : "0 reviews";
    renderPagination("#brief-reviews-page", "#brief-reviews-prev", "#brief-reviews-next");
  } catch (error) {
    if (!isCurrent()) return;
    body.innerHTML = `<tr><td colspan="6" class="empty">Could not load brief reviews: ${escapeHtml(error.message)}</td></tr>`;
    count.textContent = "Could not load reviews.";
  }
}

function loadCurrentView({ forceMonitoring = true } = {}) {
  if (!state.token || !canOpenView(state.view)) return;
  if (state.view === "dashboard") return loadDashboard();
  if (state.view === "admin-monitoring") return loadAdminMonitoring(forceMonitoring);
  if (state.view === "accounts") return loadAccounts();
  if (state.view === "login-history") return loadLoginHistory();
  if (state.view === "audit-log") return loadAuditLog();
  if (state.view === "classifications") return loadClassifications();
  if (state.view === "brief-reviews") return loadBriefReviews();
  if (state.view === "manual-review") return loadManualReview();
  if (state.view === "fault-lab") return renderFaultLabResult();
  return loadCases();
}
const VIEW_ROLES = {
  dashboard: ["analyst", "risk_lead"],
  review: ["analyst", "risk_lead"],
  analytics: ["analyst", "risk_lead"],
  classifications: ["analyst", "risk_lead"],
  "brief-reviews": ["analyst", "risk_lead"],
  "manual-review": ["analyst", "risk_lead"],
  "fault-lab": ["admin"],
  "admin-monitoring": ["admin"],
  accounts: ["admin"],
  "login-history": ["admin"],
  "audit-log": ["admin"],
};
function canOpenView(view) {
  return Object.hasOwn(VIEW_ROLES, view) && VIEW_ROLES[view].includes(state.user?.role)
    && (view !== "fault-lab" || state.faultLabEnabled);
}
function setView(view) {
  if (!canOpenView(view)) return;
  if (state.manualReviewPollTimer !== null) clearTimeout(state.manualReviewPollTimer);
  state.manualReviewPollTimer = null;
  state.view = view;
  sessionStorage.setItem(SESSION_VIEW_KEY, view);
  const dashboard = view === "dashboard";
  const adminMonitoring = view === "admin-monitoring";
  const analytics = view === "analytics";
  const classifications = view === "classifications";
  const briefReviews = view === "brief-reviews";
  const manualReview = view === "manual-review";
  const faultLab = view === "fault-lab";
  const accounts = view === "accounts";
  const loginHistory = view === "login-history";
  const auditLog = view === "audit-log";
  const showDecisionSummary = ["review", "analytics", "classifications"].includes(view);
  const queueWorkspace = ["review", "analytics", "classifications"].includes(view);
  state.page = 0;
  state.manualReviewPage = 0;
  $("#work-queue-layout").classList.toggle("with-summary", showDecisionSummary);
  $("#work-queue-layout").classList.toggle("hidden", !queueWorkspace);
  $("#dashboard-nav").classList.toggle("active", dashboard);
  $("#admin-monitoring-nav").classList.toggle("active", adminMonitoring);
  $("#accounts-nav").classList.toggle("active", accounts);
  $("#login-history-nav").classList.toggle("active", loginHistory);
  $("#audit-log-nav").classList.toggle("active", auditLog);
  $("#review-nav").classList.toggle("active", view === "review");
  $("#analytics-nav").classList.toggle("active", analytics);
  $("#classifications-nav").classList.toggle("active", classifications);
  $("#brief-reviews-nav").classList.toggle("active", briefReviews);
  $("#manual-review-nav").classList.toggle("active", manualReview);
  $("#fault-lab-nav").classList.toggle("active", faultLab);
  const pageTitles = {
    dashboard: "Risk Overview",
    review: "Review Queue",
    analytics: "Risk Analytics",
    classifications: "Decision History",
    "brief-reviews": "Brief Reviews",
    "manual-review": "Manual Review",
    "fault-lab": "Fault Injection",
    "admin-monitoring": "System Monitoring",
    accounts: "Account Management",
    "login-history": "Login History",
    "audit-log": "Audit Log",
  };
  $("#page-title").textContent = pageTitles[view];
  $("#review-kpi-grid").classList.toggle("hidden", view !== "review");
  $("#analytics-kpi-grid").classList.toggle("hidden", !analytics);
  $("#analytics-decisions").classList.toggle("hidden", !showDecisionSummary);
  $("#dashboard-content").classList.toggle("hidden", !dashboard);
  $("#admin-monitoring-content").classList.toggle("hidden", !adminMonitoring);
  $("#accounts-content").classList.toggle("hidden", !accounts);
  $("#login-history-content").classList.toggle("hidden", !loginHistory);
  $("#audit-log-content").classList.toggle("hidden", !auditLog);
  $("#review-content").classList.toggle("hidden", !["review", "analytics"].includes(view));
  $("#classifications-content").classList.toggle("hidden", !classifications);
  $("#brief-reviews-content").classList.toggle("hidden", !briefReviews);
  $("#manual-review-content").classList.toggle("hidden", !manualReview);
  $("#fault-lab-content").classList.toggle("hidden", !faultLab);
  if (manualReview) renderManualReview();
  const leadQueue = analytics && state.user?.role === "risk_lead";
  $("#queue-title").textContent = leadQueue
    ? "Escalated Cases"
    : analytics ? "High & Medium Risk Transactions" : "Case Review Queue";
  $("#queue-description").textContent = leadQueue
    ? "Cases a risk analyst escalated, waiting for a Risk Lead decision."
    : analytics
      ? "Transactions ranked by model-predicted fraud probability."
      : "Cases across all risk levels, ordered by model confidence.";
  animateCurrentView();
  loadCurrentView();
}

function formatLocalTime(value) {
  return value ? new Date(value).toLocaleString(displayLocale()) : "—";
}
async function loadAccounts() {
  const search = $("#account-search").value.trim();
  const params = new URLSearchParams({ limit: "100" });
  if (search) params.set("search", search);
  try {
    const result = await api(`/admin/users?${params}`);
    $("#accounts-body").innerHTML = result.items.length
      ? result.items.map((account) => {
        const isCurrentUser = account.username === state.user.username;
        const action = account.active ? "Lock" : "Unlock";
        return `<tr>
          <td><b>${escapeHtml(account.username)}</b></td>
          <td>${escapeHtml(account.display_name)}</td>
          <td>${escapeHtml(account.email || "—")}</td>
          <td>${escapeHtml(titleCase(account.role))}</td>
          <td><span class="account-state ${account.active ? "active" : "locked"}">${account.active ? "Active" : "Locked"}</span></td>
          <td>${escapeHtml(formatLocalTime(account.created_at))}</td>
          <td>${isCurrentUser
            ? `<span class="muted">Current account</span>`
            : `<button class="account-status-button secondary-button" type="button" data-user-id="${escapeHtml(account.user_id)}" data-active="${account.active}">${action}</button>`}</td>
        </tr>`;
      }).join("")
      : `<tr><td colspan="7" class="empty">No accounts found.</td></tr>`;
  } catch (error) {
    $("#accounts-body").innerHTML = `<tr><td colspan="7" class="empty">Could not load accounts: ${escapeHtml(error.message)}</td></tr>`;
    showToast(error.message);
  }
}
async function createAccount(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const fields = Object.fromEntries(new FormData(form));
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  try {
    await api("/admin/users", { method: "POST", body: JSON.stringify(fields) });
    form.reset();
    showToast("Account created");
    await loadAccounts();
  } catch (error) {
    showToast(error.message);
  } finally {
    submit.disabled = false;
  }
}
async function updateAccountStatus(button) {
  const active = button.dataset.active === "true";
  const nextStatus = !active;
  const message = nextStatus ? "Unlock this account?" : "Lock this account and revoke its active sessions?";
  if (!window.confirm(window.FraudPreferences
    ? window.FraudPreferences.translateText(message, document.documentElement.lang)
    : message)) return;
  button.disabled = true;
  try {
    await api(`/admin/users/${encodeURIComponent(button.dataset.userId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ active: nextStatus }),
    });
    showToast(nextStatus ? "Account unlocked" : "Account locked");
    await loadAccounts();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}
async function loadLoginHistory() {
  const username = $("#login-history-search").value.trim();
  const params = new URLSearchParams({ limit: "100" });
  if (username) params.set("username", username);
  try {
    const result = await api(`/admin/login-history?${params}`);
    $("#login-history-body").innerHTML = result.items.length
      ? result.items.map((entry) => `<tr>
          <td>${escapeHtml(entry.username)}</td>
          <td>${escapeHtml(entry.role ? titleCase(entry.role) : "—")}</td>
          <td><span class="auth-result ${entry.success ? "success" : "failed"}">${entry.success ? "Successful" : "Failed"}</span></td>
          <td>${escapeHtml(formatLocalTime(entry.occurred_at))}</td>
        </tr>`).join("")
      : `<tr><td colspan="4" class="empty">No sign-in events found.</td></tr>`;
  } catch (error) {
    $("#login-history-body").innerHTML = `<tr><td colspan="4" class="empty">Could not load login history: ${escapeHtml(error.message)}</td></tr>`;
    showToast(error.message);
  }
}
async function loadAuditLog() {
  const search = $("#audit-log-search").value.trim();
  const params = new URLSearchParams({ limit: "100" });
  if (search) params.set("search", search);
  try {
    const result = await api(`/admin/audit-log?${params}`);
    $("#audit-log-body").innerHTML = result.items.length
      ? result.items.map((entry) => {
        const details = entry.detail ? JSON.stringify(entry.detail) : "";
        return `<tr>
          <td>${escapeHtml(formatLocalTime(entry.ts))}</td>
          <td>${escapeHtml(entry.actor)}</td>
          <td>${escapeHtml(entry.event)}</td>
          <td>${escapeHtml(`${entry.entity} · ${entry.entity_id}`)}</td>
          <td><code>${escapeHtml(details)}</code></td>
        </tr>`;
      }).join("")
      : `<tr><td colspan="5" class="empty">No audit events found.</td></tr>`;
  } catch (error) {
    $("#audit-log-body").innerHTML = `<tr><td colspan="5" class="empty">Could not load audit log: ${escapeHtml(error.message)}</td></tr>`;
    showToast(error.message);
  }
}

function renderFaultLabResult() {
  const result = state.faultLabResult;
  const host = $("#fault-lab-result");
  if (!result) {
    host.innerHTML = state.faultLabError
      ? `<p class="fault-lab-error">${escapeHtml(state.faultLabError)}</p>`
      : `<p class="muted">No test transaction submitted yet.</p>`;
    return;
  }
  const errors = Array.isArray(result.validation_errors) ? result.validation_errors : [];
  const probability = typeof result.calibrated_prob === "number"
    ? `${(result.calibrated_prob * 100).toFixed(2)}%` : "—";
  host.innerHTML = `
    <dl>
      <dt>txn_id</dt><dd>${escapeHtml(result.txn_id || "—")}</dd>
      <dt>trace_id</dt><dd>${escapeHtml(result.trace_id || "—")}</dd>
      <dt>status</dt><dd>${escapeHtml(result.status || "QUEUED")}</dd>
      <dt>risk_level</dt><dd>${escapeHtml(result.risk_level || "—")}</dd>
      <dt>fraud probability</dt><dd>${escapeHtml(probability)}</dd>
    </dl>
    ${result.label_leak_dropped
      ? `<p class="label-leak-message">Label leakage blocked: the API removed <code>is_fraud = ${escapeHtml(String(result.leaked_label))}</code> before queueing, so the model scored this transaction without it.</p>`
      : ""}
    <b>Scoring feedback</b>
    ${renderValidationErrors(errors, "No scoring errors.")}
    ${result.status === "MANUAL_FALLBACK_UNSCORED"
      ? `<p class="manual-fallback-message">This transaction was routed to Manual Review. <button class="secondary-button" type="button" data-open-manual-review>Open Manual Review</button></p>`
      : ""}
    ${state.faultLabError ? `<p class="fault-lab-error">${escapeHtml(state.faultLabError)}</p>` : ""}
  `;
  host.querySelector("[data-open-manual-review]")?.addEventListener("click", () => setView("manual-review"));
}
function renderFaultInjectionConfig(config) {
  $("#ml-failure-rate").value = String(Number((config.failure_rate * 100).toFixed(2)));
  $("#ml-latency-ms").value = String(config.latency_ms);
  $("#llm-failure-rate").value = String(Number((config.llm.failure_rate * 100).toFixed(2)));
  $("#llm-latency-ms").value = String(config.llm.latency_ms);
  $("#fault-injection-status").textContent = config.enabled
    ? `Enabled · ML: ${config.active ? "faults active" : "normal"} · LLM: ${config.llm.active ? "faults active" : "normal"}`
    : "Fault injection is disabled by server configuration.";
  $("#fault-injection-apply").disabled = !config.enabled;
}
async function loadFaultInjectionConfig() {
  try {
    renderFaultInjectionConfig(await api("/admin/fault-injection"));
  } catch (error) {
    $("#fault-injection-status").textContent = `Could not load configuration: ${error.message}`;
    $("#fault-injection-apply").disabled = true;
  }
}
async function saveFaultInjectionConfig(clear = false) {
  const apply = $("#fault-injection-apply");
  const clearButton = $("#fault-injection-clear");
  apply.disabled = true;
  clearButton.disabled = true;
  $("#fault-injection-status").textContent = "Updating...";
  try {
    const config = clear
      ? await api("/admin/fault-injection", { method: "DELETE" })
      : await api("/admin/fault-injection", {
        method: "PUT",
        body: JSON.stringify({
          ml_failure_rate: Number($("#ml-failure-rate").value) / 100,
          ml_latency_ms: Number($("#ml-latency-ms").value),
          llm_failure_rate: Number($("#llm-failure-rate").value) / 100,
          llm_latency_ms: Number($("#llm-latency-ms").value),
        }),
      });
    renderFaultInjectionConfig(config);
  } catch (error) {
    $("#fault-injection-status").textContent = `Could not update configuration: ${error.message}`;
    apply.disabled = false;
  } finally {
    clearButton.disabled = false;
  }
}
function renderManualReview() {
  const list = $("#manual-review-list");
  const historyView = state.manualReviewTab === "history";
  $("#manual-review-pending-tab").classList.toggle("active", !historyView);
  $("#manual-review-history-tab").classList.toggle("active", historyView);
  $("#manual-review-pending-tab").setAttribute("aria-selected", String(!historyView));
  $("#manual-review-history-tab").setAttribute("aria-selected", String(historyView));
  const items = historyView ? state.manualReviewHistoryItems : state.manualReviewItems;
  const total = historyView ? state.manualReviewHistoryTotal : state.manualReviewTotal;
  if (historyView) {
    list.innerHTML = items.length ? items.map((item) => {
      const received = item.created_at ? new Date(item.created_at).toLocaleString("vi-VN") : "—";
      return `<article class="manual-review-item" data-manual-history-case="${escapeHtml(item.case_id)}">
        <header><div><b>Case #${escapeHtml(item.case_id)} · ${escapeHtml(item.txn_id)}</b><small>Reviewed ${escapeHtml(received)} · Trace ${escapeHtml(item.trace_id || "—")}</small></div><span class="status status-${escapeHtml(String(item.status || "OPEN").toLowerCase())}">${escapeHtml(titleCase(item.status || "OPEN"))}</span></header>
        <div class="manual-review-errors"><b>Scoring feedback</b>${renderValidationErrors(item.validation_errors)}</div>
        <details><summary>Transaction data</summary><pre>${escapeHtml(JSON.stringify(item.transaction || {}, null, 2))}</pre></details>
        <div class="manual-review-actions">
          <label>Risk level
            <select data-manual-history-risk>
              <option value="LOW"${item.risk_level === "LOW" ? " selected" : ""}>Low</option><option value="MEDIUM"${item.risk_level === "MEDIUM" ? " selected" : ""}>Medium</option><option value="HIGH"${item.risk_level === "HIGH" ? " selected" : ""}>High</option>
            </select>
          </label>
          <label>Review reason
            <input data-manual-history-reason maxlength="2000" value="${escapeHtml(item.reason || "")}" placeholder="Explain your assessment" />
          </label>
          <div class="manual-history-actions"><button class="primary-button" type="button" data-update-manual-assessment>Save changes</button><button class="secondary-button" type="button" data-open-manual-case>Open case</button></div>
        </div>
      </article>`;
    }).join("") : `<p class="muted">No manual assessments have been saved yet.</p>`;
    list.querySelectorAll("[data-manual-history-case]").forEach((card) => {
      const caseId = card.dataset.manualHistoryCase;
      card.querySelector("[data-update-manual-assessment]").addEventListener("click", (event) =>
        updateManualAssessment(caseId, event.currentTarget)
      );
      card.querySelector("[data-open-manual-case]").addEventListener("click", () => {
        setView("review");
        void openDetail(caseId);
      });
    });
    const first = total ? state.manualReviewPage * state.pageSize + 1 : 0;
    const last = Math.min((state.manualReviewPage + 1) * state.pageSize, total);
    $("#manual-review-count").textContent = `${first}-${last} / ${total} reviewed`;
    $("#manual-review-page").textContent = `${state.manualReviewPage + 1}`;
    $("#manual-review-prev").disabled = state.manualReviewPage === 0;
    $("#manual-review-next").disabled = last >= total;
    return;
  }
  list.innerHTML = items.length ? items.map((item) => {
    const transaction = JSON.stringify(item.transaction || {}, null, 2);
    const received = item.created_at ? new Date(item.created_at).toLocaleString(displayLocale()) : "—";
    return `<article class="manual-review-item" data-manual-review-txn="${escapeHtml(item.txn_id)}">
      <header><div><b>${escapeHtml(item.txn_id)}</b><small>Received ${escapeHtml(received)} · Trace ${escapeHtml(item.trace_id || "—")}</small></div><span class="status status-open">Unscored</span></header>
      <div class="manual-review-errors"><b>Scoring feedback</b>${renderValidationErrors(item.validation_errors)}</div>
      <details><summary>Transaction data</summary><pre>${escapeHtml(transaction)}</pre></details>
      <div class="manual-review-actions">
        <label>Risk level
          <select data-manual-review-risk>
            <option value="">Select a risk level</option><option value="LOW">Low</option><option value="MEDIUM">Medium</option><option value="HIGH">High</option>
          </select>
        </label>
        <label>Review reason
          <input data-manual-review-reason maxlength="2000" placeholder="Explain your assessment" />
        </label>
        <button class="primary-button" type="button" data-create-review-case>Create review case</button>
      </div>
    </article>`;
  }).join("") : `<p class="muted">No transactions are waiting for manual review.</p>`;
  list.querySelectorAll("[data-manual-review-txn]").forEach((card) => {
    const txnId = card.dataset.manualReviewTxn;
    const riskInput = card.querySelector("[data-manual-review-risk]");
    const reasonInput = card.querySelector("[data-manual-review-reason]");
    const draft = state.manualReviewDrafts.get(txnId);
    if (draft) {
      riskInput.value = draft.riskLevel;
      reasonInput.value = draft.reason;
    }
    const saveDraft = () => {
      const current = { riskLevel: riskInput.value, reason: reasonInput.value };
      if (current.riskLevel || current.reason) state.manualReviewDrafts.set(txnId, current);
      else state.manualReviewDrafts.delete(txnId);
    };
    riskInput.addEventListener("change", saveDraft);
    reasonInput.addEventListener("input", saveDraft);
    card.querySelector("[data-create-review-case]").addEventListener("click", (event) =>
      createManualReviewCase(txnId, event.currentTarget)
    );
  });
  const first = state.manualReviewTotal ? state.manualReviewPage * state.pageSize + 1 : 0;
  const last = Math.min((state.manualReviewPage + 1) * state.pageSize, state.manualReviewTotal);
  $("#manual-review-count").textContent = `${first}-${last} / ${state.manualReviewTotal} transactions`;
  $("#manual-review-page").textContent = `${state.manualReviewPage + 1}`;
  $("#manual-review-prev").disabled = state.manualReviewPage === 0;
  $("#manual-review-next").disabled = last >= state.manualReviewTotal;
}
function scheduleManualReviewRefresh() {
  if (state.manualReviewPollTimer !== null) clearTimeout(state.manualReviewPollTimer);
  state.manualReviewPollTimer = null;
  if (!state.token || state.view !== "manual-review") return;
  state.manualReviewPollTimer = setTimeout(() => {
    state.manualReviewPollTimer = null;
    void loadManualReview();
  }, 10000);
}
async function loadManualReview() {
  const requestId = ++state.manualReviewRequestId;
  try {
    const historyView = state.manualReviewTab === "history";
    const params = new URLSearchParams({
      limit: String(state.pageSize),
      offset: String(state.manualReviewPage * state.pageSize),
    });
    const result = await api(`/cases/manual-review/${historyView ? "history" : "queue"}?${params}`);
    if (requestId !== state.manualReviewRequestId) return;
    const previousTotal = historyView ? state.manualReviewHistoryTotal : state.manualReviewTotal;
    const previousItems = historyView ? state.manualReviewHistoryItems : state.manualReviewItems;
    const itemsChanged = result.total !== previousTotal
      || (result.items || []).length !== previousItems.length
      || (result.items || []).some((item, index) => {
        const previous = previousItems[index];
        return item.txn_id !== previous?.txn_id
          || (historyView && (item.case_id !== previous?.case_id
            || item.risk_level !== previous?.risk_level
            || item.reason !== previous?.reason
            || item.status !== previous?.status
            || item.updated_at !== previous?.updated_at));
      });
    if (historyView) {
      state.manualReviewHistoryItems = result.items || [];
      state.manualReviewHistoryTotal = Number(result.total) || 0;
    } else {
      state.manualReviewItems = result.items || [];
      state.manualReviewTotal = Number(result.total) || 0;
      const badge = $("#manual-review-nav-count");
      badge.textContent = new Intl.NumberFormat("en-US").format(state.manualReviewTotal);
      badge.classList.toggle("hidden", !state.manualReviewTotal);
    }
    const currentTotal = historyView ? state.manualReviewHistoryTotal : state.manualReviewTotal;
    if (!historyView && state.view === "manual-review" && state.manualReviewPage > 0 && currentTotal > previousTotal) {
      state.manualReviewPage = 0;
      void loadManualReview();
      return;
    }
    if (state.view === "manual-review" && itemsChanged) renderManualReview();
    scheduleManualReviewRefresh();
  } catch (error) {
    if (requestId !== state.manualReviewRequestId || state.view !== "manual-review") return;
    $("#manual-review-list").innerHTML = `<p class="fault-lab-error">Could not load manual review queue: ${escapeHtml(error.message)}</p>`;
    showToast(error.message);
    scheduleManualReviewRefresh();
  }
}
async function updateManualAssessment(caseId, button) {
  const item = button.closest("[data-manual-history-case]");
  const riskLevel = item.querySelector("[data-manual-history-risk]").value;
  const reason = item.querySelector("[data-manual-history-reason]").value.trim();
  if (!reason) {
    showToast("Enter a review reason.");
    return;
  }
  button.disabled = true;
  try {
    await api(`/cases/manual-review/history/${caseId}`, {
      method: "PUT",
      body: JSON.stringify({ risk_level: riskLevel, reason }),
    });
    showToast("Manual assessment updated.");
    await loadManualReview();
  } catch (error) {
    showToast(error.message);
    button.disabled = false;
  }
}
async function createManualReviewCase(txnId, button) {
  const item = button.closest("[data-manual-review-txn]");
  const riskLevel = item.querySelector("[data-manual-review-risk]").value;
  const reason = item.querySelector("[data-manual-review-reason]").value.trim();
  if (!riskLevel || !reason) {
    showToast("Select a risk level and enter a review reason.");
    return;
  }
  button.disabled = true;
  try {
    const result = await api("/cases/manual", {
      method: "POST",
      body: JSON.stringify({ txn_id: txnId, risk_level: riskLevel, reason }),
    });
    state.manualReviewDrafts.delete(txnId);
    state.manualReviewTotal = Math.max(0, state.manualReviewTotal - 1);
    $("#manual-review-nav-count").textContent = new Intl.NumberFormat("en-US").format(state.manualReviewTotal);
    $("#manual-review-nav-count").classList.toggle("hidden", !state.manualReviewTotal);
    state.manualReviewTab = "history";
    state.manualReviewPage = 0;
    void loadManualReview();
    showToast("Review case created. Opening it for assessment.");
    setView("review");
    void openDetail(result.case_id);
  } catch (error) {
    showToast(error.message);
    button.disabled = false;
  }
}
function makeFaultLabTxnId() {
  const id = typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  return `fault-lab-${id}`;
}
function buildFaultLabPayload() {
  if (!state.faultLabPreviewTxnId) state.faultLabPreviewTxnId = makeFaultLabTxnId();
  const payload = {
    trans_num: "fault-lab-preview",
    trans_date_trans_time: "2026-01-15T12:00:00Z",
    cc_num: "4111111111111111",
    merchant: "fraud_Kirlin and Sons",
    category: "shopping_pos",
    amt: 42.5,
    lat: 37.7749,
    long: -122.4194,
    merch_lat: 37.7849,
    merch_long: -122.4094,
    city: "San Francisco",
    state: "CA",
  };
  const mode = $("#fault-lab-kind").value;
  if (mode === "missing") {
    delete payload[$("#fault-lab-missing-field").value];
  } else if (mode === "type") {
    payload[$("#fault-lab-type-field").value] = $("#fault-lab-type-value").value;
  } else if (mode === "invalid") {
    const field = $("#fault-lab-invalid-value").value;
    payload[field] = field === "amt" ? -100 : 999;
  } else if (mode === "leak") {
    payload.is_fraud = Number($("#fault-lab-leak-value").value);
  } else if (mode === "advanced") {
    const advanced = JSON.parse($("#fault-lab-json").value);
    if (!advanced || typeof advanced !== "object" || Array.isArray(advanced)) {
      throw new Error("Payload must be a JSON object.");
    }
    return { ...advanced, trans_num: state.faultLabPreviewTxnId };
  }
  return { ...payload, trans_num: state.faultLabPreviewTxnId };
}
function renderFaultLabComposer() {
  const mode = $("#fault-lab-kind").value;
  $("#fault-lab-missing-options").classList.toggle("hidden", mode !== "missing");
  $("#fault-lab-type-options").classList.toggle("hidden", mode !== "type");
  $("#fault-lab-invalid-options").classList.toggle("hidden", mode !== "invalid");
  $("#fault-lab-leak-options").classList.toggle("hidden", mode !== "leak");
  $("#fault-lab-advanced-options").classList.toggle("hidden", mode !== "advanced");
  try {
    const payload = buildFaultLabPayload();
    $("#fault-lab-input-error").textContent = "";
    $("#fault-lab-preview-json").textContent = JSON.stringify(payload, null, 2);
  } catch (error) {
    $("#fault-lab-input-error").textContent = error.message;
    $("#fault-lab-preview-json").textContent = "";
  }
}
async function pollFaultLabResult(txnId) {
  try {
    for (let attempt = 0; attempt < 30; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const result = await api(`/transactions/${encodeURIComponent(txnId)}/result`);
      if (state.faultLabResult?.txn_id !== txnId) return;
      if (result.status === "PENDING") continue;
      state.faultLabResult = { ...state.faultLabResult, ...result };
      state.faultLabError = "";
      renderFaultLabResult();
      if (result.status === "MANUAL_FALLBACK_UNSCORED") void loadManualReview();
      return;
    }
    if (state.faultLabResult?.txn_id !== txnId) return;
    state.faultLabError = "The transaction was submitted, but no result was received.";
    renderFaultLabResult();
  } catch (error) {
    if (state.faultLabResult?.txn_id !== txnId) return;
    state.faultLabError = `Could not retrieve the result: ${error.message}`;
    renderFaultLabResult();
  }
}
async function submitFaultLab() {
  const button = $("#fault-lab-submit");
  state.faultLabError = "";
  let payload;
  try {
    payload = buildFaultLabPayload();
  } catch (error) {
    $("#fault-lab-input-error").textContent = error.message;
    return;
  }
  state.faultLabPreviewTxnId = makeFaultLabTxnId();
  payload.trans_num = state.faultLabPreviewTxnId;
  $("#fault-lab-preview-json").textContent = JSON.stringify(payload, null, 2);
  if ($("#fault-lab-kind").value === "advanced") {
    $("#fault-lab-json").value = JSON.stringify(payload, null, 2);
  }
  button.disabled = true;
  try {
    const queued = await api("/fault-lab/transactions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    $("#fault-lab-json").value = JSON.stringify({ ...payload, trans_num: queued.txn_id }, null, 2);
    state.faultLabResult = queued;
    state.faultLabPreviewTxnId = makeFaultLabTxnId();
    renderFaultLabResult();
    renderFaultLabComposer();
    if (queued.status === "QUEUED") void pollFaultLabResult(queued.txn_id);
  } catch (error) {
    state.faultLabError = error.message;
    renderFaultLabResult();
  } finally {
    button.disabled = false;
  }
}

async function loadTestBatch() {
  try {
    const current = await api(`/demo/simulator?initial_offset=${state.testOffset}&initial_tps=${state.simulatorTps}`);
    applySimulatorState(current);
    const action = current.running ? "stop" : "start";
    const tps = action === "start" ? readSimulatorTps() : undefined;
    const result = await api("/demo/simulator", {
      method: "POST",
      body: JSON.stringify({ action, ...(tps === undefined ? {} : { tps }) }),
    });
    applySimulatorState(result);
    showToast(action === "stop" ? "Simulator stopped across all pages" : "Simulator started");
  } catch (error) {
    showToast(error.message);
    if (/transactions\/sec/.test(error.message)) $("#simulator-tps").focus();
  }
}
async function resetDemoData() {
  if (!window.confirm("This deletes simulator-generated transactions, their cases and review actions, then immediately restarts replay from the beginning. Continue?")) return;
  const button = $("#reset-demo-data");
  button.disabled = true;
  try {
    const result = await api("/demo/reset", { method: "POST" });
    state.page = 0;
    state.lastSimulatorViewRefresh = Date.now();
    applySimulatorState(result);
    loadCurrentView();
    showToast(`Deleted ${result.deleted_transactions} demo transactions and ${result.deleted_cases} cases; replay restarted`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}
async function syncSimulatorState() {
  if (!state.token || state.simulatorPolling) return;
  state.simulatorPolling = true;
  try {
    const result = await api(`/demo/simulator?initial_offset=${state.testOffset}&initial_tps=${state.simulatorTps}`);
    state.simulatorSyncError = "";
    applySimulatorState(result);
  } finally {
    state.simulatorPolling = false;
  }
}
function applySimulatorState(simulator, broadcast = true) {
  if (simulator.version < state.simulatorVersion) return;
  const previousOffset = state.testOffset;
  const previousTps = state.simulatorTps;
  const wasRunning = state.simulatorRunning;
  state.testOffset = simulator.offset;
  state.simulatorTps = simulator.tps;
  state.simulatorVersion = simulator.version;
  state.simulatorRunning = simulator.running;
  state.simulatorError = simulator.error;
  const sampledAt = Date.now();
  const history = Array.isArray(simulator.open_case_rate_history)
    ? simulator.open_case_rate_history
    : [];
  state.simulatorHistory = history.map((point) => {
    const low = Number(point.low) || 0;
    const medium = Number(point.medium) || 0;
    const high = Number(point.high) || 0;
    const value = Number(point.value);
    return {
      timestamp: Number(point.timestamp) * 1000,
      low,
      medium,
      high,
      total: Number.isFinite(value) ? value : low + medium + high,
    };
  });
  if (!state.simulatorHistory.length) {
    state.simulatorHistory.push({
      timestamp: sampledAt,
      low: 0,
      medium: 0,
      high: 0,
      total: Number(simulator.open_cases_per_second) || 0,
    });
  }
  const cutoff = sampledAt - SIMULATOR_CHART_WINDOW_SECONDS * 1000;
  state.simulatorHistory = state.simulatorHistory.filter((point) => point.timestamp >= cutoff);
  if (state.view === "admin-monitoring") renderSimulatorChart();
  $("#simulator-actual-tps").textContent = simulator.history_loading && simulator.running && !simulator.offset
    ? "Loading 7 days of card history before the replay…"
    : `New cases (5-sec avg): ${Number(simulator.open_cases_per_second || 0).toLocaleString("en-US", { maximumFractionDigits: 1 })} / sec`;
  const offsetChanged = state.testOffset !== previousOffset;
  if (offsetChanged) localStorage.setItem("fraud_test_offset", String(state.testOffset));
  if (state.simulatorTps !== previousTps) localStorage.setItem("fraud_simulator_tps", String(state.simulatorTps));
  if (!state.simulatorTpsInputDirty) $("#simulator-tps").value = String(state.simulatorTps);
  if (wasRunning !== state.simulatorRunning) setSimulatorRunning(state.simulatorRunning);
  const simulatorError = $("#simulator-error");
  simulatorError.textContent = state.simulatorError ? `Simulator stopped: ${state.simulatorError}` : "";
  simulatorError.classList.toggle("hidden", !state.simulatorError);
  if (state.simulatorError && state.simulatorError !== state.simulatorSyncError) {
    state.simulatorSyncError = state.simulatorError;
  }
  if (offsetChanged && state.view !== "brief-reviews" && sampledAt - state.lastSimulatorViewRefresh >= 3000) {
    state.lastSimulatorViewRefresh = sampledAt;
    void loadCurrentView({ forceMonitoring: false });
  }
  if (broadcast) simulatorChannel?.postMessage({ type: "simulator-state", state: simulator });
}
simulatorChannel?.addEventListener("message", ({ data }) => {
  if (state.token && state.user && data?.type === "simulator-state") applySimulatorState(data.state, false);
});
function setSimulatorRunning(running) {
  state.simulatorRunning = running;
  const button = $("#load-test-batch");
  const icon = running
    ? '<svg class="symbol-icon button-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none" /></svg>'
    : '<svg class="symbol-icon button-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor" stroke="none" /></svg>';
  button.innerHTML = `${icon}${running ? "Stop Simulator" : "Run Simulator"}`;
  button.classList.toggle("warn", running);
}
function readSimulatorTps() {
  const input = $("#simulator-tps");
  const tps = Number(input.value);
  if (!input.value || !Number.isInteger(tps) || tps < 1 || tps > MAX_SIMULATOR_TPS) {
    throw new Error(`Enter an integer from 1 to ${MAX_SIMULATOR_TPS} transactions/sec`);
  }
  return tps;
}
async function openDetail(caseId, editDecision = false) {
  try {
    const item = await api(`/cases/${caseId}`); state.selected = item;
    const caseHash = `#case/${encodeURIComponent(item.case_id)}`;
    if (!state.detailRouteActive && window.history?.pushState) {
      if (window.location.hash !== caseHash) window.history.pushState({ caseReviewDetail: true }, "", caseHash);
      state.detailRouteActive = true;
    }
    const transaction = Object.entries(item.transaction || {}).map(([key, value]) => `<div class="data-field"><small>${escapeHtml(titleCase(key))}</small><b>${escapeHtml(value)}</b></div>`).join("");
    const validationSection = item.scoring_status !== "SCORED"
      ? `<section class="detail-section manual-validation-section"><h4>Manual review · transaction was not scored</h4>${renderValidationErrors(item.validation_errors)}</section>`
      : "";
    $("#detail-title").textContent = `Case #${item.run_number ?? item.case_id}`;
    const terminal = ["CLOSED", "DISMISSED", "CONFIRMED_FRAUD", "CONFIRMED_SIMULATED"].includes(item.status);
    const hasPreviousOutcome = (item.actions || []).some((action) =>
      action.action.startsWith("OUTCOME_")
    );
    const reclassifying = editDecision && hasPreviousOutcome &&
      ["CONFIRMED_FRAUD", "DISMISSED"].includes(item.status);
    const decisionLocked = terminal && !reclassifying;
    const analystReview = state.user?.role === "analyst";
    const canEscalate = analystReview && !reclassifying && !decisionLocked;
    const canReturn = state.user?.role === "risk_lead" && item.status === "ESCALATED";
    const moreInfoAction = analystReview ? "NEEDS_MORE_INFO" : canReturn ? "RETURN" : "";
    const actionHistory = (item.actions || []).map((action) =>
      `<li><b>${escapeHtml(decisionLabel(action.action))}</b><span>${escapeHtml(action.actor)} · ${new Date(action.created_at).toLocaleString(displayLocale())}</span>${action.note ? `<p>${escapeHtml(action.note)}</p>` : ""}</li>`
    ).join("");
    const actionButtons = `
      <button class="decision-fraud" data-action="CONFIRMED_FRAUD">Confirm fraud</button>
      <button class="decision-dismiss" data-action="DISMISSED">Dismiss / safe</button>
      <button class="decision-evidence" data-action="INSUFFICIENT_EVIDENCE">Insufficient evidence</button>
      ${canEscalate ? '<button class="decision-escalate" data-action="ESCALATE">Escalate to Risk Lead</button>' : ""}
      ${reclassifying ? "" : `
        ${moreInfoAction ? `<button class="decision-more" data-action="${moreInfoAction}">Need more info</button>` : ""}
        <button class="decision-note" data-action="NOTE">Save note</button>`}`;
    const decisionSection = decisionLocked
      ? `<p class="decision-locked">This case already has a final outcome.</p>`
      : `${reclassifying ? `<p class="section-note reclassification-note">Revising this decision appends a new entry to the audit history.</p>` : ""}<label class="decision-note-label" for="decision-note">Review note <span>(optional)</span></label><textarea id="decision-note" maxlength="2000" placeholder="Add investigation notes or handoff context..."></textarea><div class="decision-actions">${actionButtons}</div>`;
    $("#detail-content").innerHTML =
      `<div class="case-review-grid">
        <div class="case-review-left">
          <section class="case-evidence-card">${window.RiskReview.renderOverview(item)}
            ${validationSection}
            <section class="detail-section investigation-section"><h4>Investigation checklist</h4><div class="brief">${renderBrief(item.brief, item.risk_level)}</div>${item.brief_feedback_version ? '<div id="brief-feedback"></div>' : ""}</section>
            ${window.RiskReview.renderTechnicalDetails(item)}
            <details class="transaction-details"><summary>Transaction details</summary><div class="data-grid">${transaction}</div></details>
          </section>
        </div>
        <div class="case-review-right">
          <section class="case-evidence-card risk-signals-card">${window.RiskReview.renderSignals(item)}</section>
          <section class="case-evidence-card decision-card">
            <div class="detail-section decision-section">
              <h4>${reclassifying ? "Re-evaluate decision" : analystReview ? "Analyst decision / action" : "Review decision / action"}</h4>
              <p class="section-note">Record the review outcome${canEscalate ? " or send this case to a Risk Lead" : ""}. Decisions are audited in case history. Payment or account blocking requires a separate action.</p>
              ${decisionSection}
            </div>
            ${actionHistory ? `<div class="detail-section decision-history-section"><h4>Decision history</h4><ul class="decision-history">${actionHistory}</ul></div>` : ""}
          </section>
        </div>
      </div>`;
    $("#detail-content .copy-transaction-id")?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(String(item.txn_id || ""));
        showToast("Transaction ID copied");
      } catch {
        showToast("Could not copy. The full ID is available in Model details.");
      }
    });
    $("#detail-panel").classList.add("open");
    document.body?.classList?.add("case-review-open");
    $("#detail-panel").scrollTop = 0;
    $("#detail-panel").focus?.();
    if (item.brief_feedback_version) mountBriefFeedback($("#brief-feedback"), item);
    document.querySelectorAll("[data-action]").forEach((button) => button.addEventListener("click", () => actOnCase(button.dataset.action)));
  } catch (error) { showToast(error.message); }
}

async function actOnCase(action) {
  const note = $("#decision-note")?.value.trim() || "";
  try {
    const casePath = `/cases/${state.selected.case_id}`;
    const previousOutcome = (state.selected.actions || []).some((entry) =>
      entry.action.startsWith("OUTCOME_")
    );
    if (OUTCOME_ACTIONS.includes(action)) {
      await api(`${casePath}/outcome`, {
        method: "PUT",
        body: JSON.stringify({ outcome: action, note: note || null }),
      });
    } else if (action === "RETURN") {
      await api(`${casePath}/resolve`, {
        method: "POST",
        body: JSON.stringify({ decision: action, note: note || null }),
      });
    } else {
      if (action === "NOTE" && !note) {
        showToast("Nhập nội dung ghi chú trước khi lưu");
        return;
      }
      const endpoint = action === "NOTE" && state.user?.role === "risk_lead" ? "notes" : "actions";
      await api(`${casePath}/${endpoint}`, {
        method: "POST",
        body: JSON.stringify({ action, note: note || null }),
      });
    }
    const messages = {
      CONFIRMED_FRAUD: "Đã ghi nhận xác nhận gian lận",
      DISMISSED: "Đã ghi nhận giao dịch an toàn",
      INSUFFICIENT_EVIDENCE: "Đã ghi nhận chưa đủ bằng chứng",
      ESCALATE: "Đã chuyển case lên Risk Lead",
      NEEDS_MORE_INFO: "Đã đánh dấu cần bổ sung thông tin",
      RETURN: "Đã trả case về Analyst để bổ sung thông tin",
      NOTE: "Đã lưu ghi chú",
    };
    showToast(previousOutcome && OUTCOME_ACTIONS.includes(action)
      ? "Đã cập nhật quyết định và lưu vào lịch sử"
      : messages[action]);
    closeDetail();
    await loadCurrentView();
  } catch (error) { showToast(error.message); }
}
function closeDetail(useHistory = true) {
  const shouldGoBack = useHistory && state.detailRouteActive && window.history?.state?.caseReviewDetail;
  state.detailRouteActive = false;
  state.selected = null;
  $("#detail-panel").classList.remove("open");
  document.body?.classList?.remove("case-review-open");
  if (shouldGoBack) window.history.back();
  else if (useHistory) clearCaseRoute();
}
function clearCaseRoute() {
  if (!window.location?.hash.startsWith("#case/")) return;
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
}

function saveSessionToken(token) {
  state.token = token;
  sessionStorage.setItem(SESSION_TOKEN_KEY, token);
  localStorage.removeItem(SESSION_TOKEN_KEY);
}

async function enterWorkspace(user, savedView) {
  const token = state.token;
  state.user = user;
  await loadFaultLabConfig();
  if (state.token !== token || state.user !== user) return;
  $("#retry-session").classList.add("hidden");
  updateUser();
  updateRoleNavigation();
  showApp();
  const defaultView = user.role === "admin" ? "admin-monitoring" : "dashboard";
  setView(canOpenView(savedView) ? savedView : defaultView);
  startDashboardPolling();
  if (user.role === "admin") {
    startSimulatorPolling();
    void syncSimulatorState().catch((error) => showToast(error.message));
  }
}

async function restoreSession() {
  const token = sessionStorage.getItem(SESSION_TOKEN_KEY) || localStorage.getItem(SESSION_TOKEN_KEY);
  if (!token) {
    showIntro();
    return;
  }
  saveSessionToken(token);
  const retry = $("#retry-session");
  retry.disabled = true;
  try {
    const user = await api("/auth/session", { cache: "no-store" });
    await enterWorkspace(user, sessionStorage.getItem(SESSION_VIEW_KEY));
    const caseRoute = /^#case\/(\d+)$/.exec(window.location.hash);
    if (caseRoute && state.user === user && canOpenView("review")) void openDetail(caseRoute[1]);
  } catch {
    if (state.token !== token) return;
    showLogin();
    retry.classList.remove("hidden");
    showToast("Could not reconnect. Try reconnecting or sign in again.");
  } finally {
    retry.disabled = false;
  }
}

$("#retry-session").addEventListener("click", restoreSession);
$("#google-login").addEventListener("click", () => { window.location.href = "/api/v1/auth/google"; });
$("#forgot-password").addEventListener("click", async () => {
  const email = prompt("Enter your registered email:");
  if (!email) return;
  try { const result = await fetch("/api/v1/auth/forgot-password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) }); const body = await result.json(); if (!result.ok) throw new Error(body.detail || "Could not send email"); showToast(body.message); } catch (error) { showToast(error.message); }
});
$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault(); const data = Object.fromEntries(new FormData(event.currentTarget));
  try {
    const result = await fetch("/api/v1/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
    const body = await result.json();
    if (!result.ok) throw new Error(body.detail || "Authentication failed");
    saveSessionToken(body.access_token);
    clearCaseRoute();
    await enterWorkspace({ username: data.username.trim().toLowerCase(), role: body.role });
  } catch (error) {
    showToast(error.message);
  }
});
function updateRoleNavigation() {
  const role = state.user?.role;
  document.querySelectorAll("[data-roles]").forEach((element) => {
    if (element.id === "fault-lab-nav") return;
    element.classList.toggle("hidden", !element.dataset.roles.split(",").includes(role));
  });
  $("#fault-lab-nav").classList.toggle("hidden", role !== "admin" || !state.faultLabEnabled);
}
function updateUser() { const name = state.user?.username || "Analyst"; const role = state.user?.role === "risk_lead" ? "Risk Lead" : state.user?.role === "admin" ? "Administrator" : "Risk Analyst"; $("#user-name").textContent = name; $("#user-avatar").textContent = name[0].toUpperCase(); $("#user-role").textContent = role; }
function renderProfile(profile) {
  const displayName = profile.display_name || profile.username;
  const roleLabels = {
    analyst: "Risk Analyst",
    risk_lead: "Risk Lead",
    admin: "Administrator",
  };
  $("#profile-title").textContent = displayName;
  $("#profile-username").textContent = `@${profile.username}`;
  $("#profile-role").textContent = roleLabels[profile.role] || titleCase(profile.role);
  $("#profile-avatar").textContent = displayName.charAt(0).toUpperCase();
  $("#profile-cases-reviewed").textContent = Number(profile.cases_reviewed || 0).toLocaleString("en-US");
  $("#profile-active-streak").textContent = Number(profile.active_day_streak || 0).toLocaleString("en-US");
  $("#profile-active-days").textContent = Number(profile.active_days || 0).toLocaleString("en-US");
  $("#profile-badges").innerHTML = profile.badges.map((badge) => {
    const target = Math.max(1, Number(badge.target) || 1);
    const progress = Math.max(0, Math.min(target, Number(badge.progress) || 0));
    const percentage = Math.round(progress / target * 100);
    const status = badge.earned ? "Earned" : "In progress";
    return `<article class="profile-badge ${badge.earned ? "earned" : "locked"}">
      <span class="profile-medal" aria-hidden="true">${badge.earned ? "★" : "☆"}</span>
      <div class="profile-badge-details">
        <div class="profile-badge-title"><b>${escapeHtml(badge.name)}</b><span>${status}</span></div>
        <p>${escapeHtml(badge.description)}</p>
        <div class="profile-progress" role="progressbar" aria-valuenow="${progress}" aria-valuemin="0" aria-valuemax="${target}" aria-label="${escapeHtml(badge.name)}">
          <span style="width:${percentage}%"></span>
        </div>
        <small>${progress.toLocaleString("en-US")} / ${target.toLocaleString("en-US")} cases</small>
      </div>
    </article>`;
  }).join("");
}
async function openProfile() {
  const dialog = $("#profile-dialog");
  dialog.showModal();
  $("#profile-close").setAttribute("aria-label", "Close profile");
  document.querySelector("#profile-dialog .profile-eyebrow").textContent = "RISK OPERATIONS PROFILE";
  $("#profile-badges").closest(".profile-badges").setAttribute("aria-live", "polite");
  document.querySelector("#profile-dialog .profile-badge-caption").textContent = "Earned through completed cases";
  document.querySelector("#profile-dialog .profile-badges-heading h3").textContent = "Badges";
  $("#profile-cases-reviewed").nextElementSibling.textContent = "Cases reviewed";
  $("#profile-active-streak").nextElementSibling.textContent = "Current active streak";
  $("#profile-active-days").nextElementSibling.textContent = "Total active days";
  $("#profile-badges").innerHTML = `<p class="profile-loading">Loading profile...</p>`;
  try {
    renderProfile(await api("/auth/profile"));
  } catch (error) {
    $("#profile-badges").innerHTML = `<p class="profile-loading">Could not load profile: ${escapeHtml(error.message)}</p>`;
  }
}
$("#account-button").addEventListener("click", openProfile);
$("#profile-close").addEventListener("click", () => $("#profile-dialog").close());
$("#profile-dialog").addEventListener("click", (event) => {
  if (event.target === event.currentTarget) event.currentTarget.close();
});
function logout() {
  if (state.manualReviewPollTimer !== null) clearTimeout(state.manualReviewPollTimer);
  state.manualReviewPollTimer = null;
  sessionStorage.removeItem(SESSION_TOKEN_KEY);
  sessionStorage.removeItem(SESSION_VIEW_KEY);
  localStorage.removeItem(SESSION_TOKEN_KEY);
  state.token = null;
  state.user = null;
  $("#dashboard-decision-breakdown").innerHTML = "";
  state.faultLabEnabled = false;
  state.faultLabResult = null;
  state.faultLabError = "";
  state.faultLabPreviewTxnId = null;
  state.manualReviewItems = [];
  state.manualReviewHistoryItems = [];
  state.manualReviewTotal = 0;
  state.manualReviewHistoryTotal = 0;
  state.manualReviewTab = "pending";
  state.briefReviewsUseful = true;
  $("#brief-reviews-body").innerHTML = "";
  $("#brief-reviews-useful-count").textContent = $("#brief-reviews-not-useful-count").textContent = "";
  $("#manual-review-nav-count").classList.add("hidden");
  $("#fault-lab-nav").classList.add("hidden");
  $("#fault-injection-controls").classList.add("hidden");
  $("#retry-session").classList.add("hidden");
  closeDetail(false);
  clearCaseRoute();
  showLogin();
}
$("#logout-button").addEventListener("click", logout);
$("#profile-logout-button").addEventListener("click", logout);
if (document.addEventListener) {
  document.addEventListener("fraud-language-change", () => {
    if (state.token) loadCurrentView({ forceMonitoring: false });
  });
}
$("#simulator-tps").value = String(state.simulatorTps);
$("#simulator-tps").addEventListener("input", () => { state.simulatorTpsInputDirty = true; });
$("#simulator-tps").addEventListener("change", async () => {
  const input = $("#simulator-tps");
  const previousTps = state.simulatorTps;
  try {
    const tps = readSimulatorTps();
    if (tps === previousTps) {
      state.simulatorTpsInputDirty = false;
      input.value = String(previousTps);
      return;
    }
    input.disabled = true;
    try {
      const simulator = await api("/demo/simulator", {
        method: "POST",
        body: JSON.stringify({ action: "set_speed", tps }),
      });
      state.simulatorTpsInputDirty = false;
      applySimulatorState(simulator);
    } finally {
      input.disabled = false;
    }
    showToast(`Simulator rate set to ${tps} transactions/sec`);
  } catch (error) {
    showToast(error.message);
  }
});
$("#release-labels").addEventListener("click", releaseLabels);
$("#refresh-button").addEventListener("click", loadCurrentView);
$("#load-test-batch").addEventListener("click", loadTestBatch);
$("#reset-demo-data").addEventListener("click", resetDemoData);
$("#dashboard-nav").addEventListener("click", () => setView("dashboard"));
$("#admin-monitoring-nav").addEventListener("click", () => setView("admin-monitoring"));
$("#accounts-nav").addEventListener("click", () => setView("accounts"));
$("#login-history-nav").addEventListener("click", () => setView("login-history"));
$("#audit-log-nav").addEventListener("click", () => setView("audit-log"));
for (const id of ["dashboard-review-link", "dashboard-view-all", "review-nav"]) {
  $(`#${id}`).addEventListener("click", () => setView("review"));
}
$("#analytics-nav").addEventListener("click", () => setView("analytics"));
$("#classifications-nav").addEventListener("click", () => setView("classifications"));
$("#brief-reviews-nav").addEventListener("click", () => setView("brief-reviews"));
for (const [id, useful] of [["#brief-reviews-useful", true], ["#brief-reviews-not-useful", false]]) {
  $(id).addEventListener("click", () => {
    if (state.briefReviewsUseful === useful) return;
    state.briefReviewsUseful = useful;
    state.page = 0;
    return loadBriefReviews();
  });
}
$("#brief-reviews-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-reviewed-case]");
  if (button) return openDetail(button.dataset.reviewedCase);
});
$("#brief-reviews-prev").addEventListener("click", () => {
  state.page -= 1;
  return loadBriefReviews();
});
$("#brief-reviews-next").addEventListener("click", () => {
  state.page += 1;
  return loadBriefReviews();
});
$("#manual-review-nav").addEventListener("click", () => setView("manual-review"));
$("#manual-review-pending-tab").addEventListener("click", () => {
  state.manualReviewTab = "pending";
  state.manualReviewPage = 0;
  renderManualReview();
  void loadManualReview();
});
$("#manual-review-history-tab").addEventListener("click", () => {
  state.manualReviewTab = "history";
  state.manualReviewPage = 0;
  renderManualReview();
  void loadManualReview();
});
$("#fault-lab-nav").addEventListener("click", () => setView("fault-lab"));
$("#account-create-form").addEventListener("submit", createAccount);
$("#accounts-body").addEventListener("click", (event) => {
  const button = event.target.closest(".account-status-button");
  if (button) void updateAccountStatus(button);
});
let accountSearchTimer;
$("#account-search").addEventListener("input", () => {
  clearTimeout(accountSearchTimer);
  accountSearchTimer = setTimeout(() => void loadAccounts(), 250);
});
let loginHistorySearchTimer;
$("#login-history-search").addEventListener("input", () => {
  clearTimeout(loginHistorySearchTimer);
  loginHistorySearchTimer = setTimeout(() => void loadLoginHistory(), 250);
});
let auditLogSearchTimer;
$("#audit-log-search").addEventListener("input", () => {
  clearTimeout(auditLogSearchTimer);
  auditLogSearchTimer = setTimeout(() => void loadAuditLog(), 250);
});
$("#fault-lab-submit").addEventListener("click", submitFaultLab);
$("#fault-injection-apply").addEventListener("click", () => saveFaultInjectionConfig());
$("#fault-injection-clear").addEventListener("click", () => saveFaultInjectionConfig(true));
$("#dashboard-search").addEventListener("keydown", (event) => {
  if (event.key !== "Enter") return;
  $("#search-input").value = event.currentTarget.value.trim();
  state.page = 0;
  setView("review");
  renderCases();
});
$("#search-input").addEventListener("input", renderCases);

function bindPageButtons(previousButton, nextButton, loadPage) {
  $(previousButton).addEventListener("click", () => {
    if (state.page === 0) return;
    state.page -= 1;
    void loadPage();
  });
  $(nextButton).addEventListener("click", () => {
    if ((state.page + 1) * state.pageSize >= state.total) return;
    state.page += 1;
    void loadPage();
  });
}
bindPageButtons("#prev-page", "#next-page", loadCases);
bindPageButtons("#classification-prev", "#classification-next", loadClassifications);

const resetClassificationPageAndLoad = () => {
  state.page = 0;
  void loadClassifications();
};
let classificationSearchTimer;
$("#classification-search").addEventListener("input", () => {
  clearTimeout(classificationSearchTimer);
  classificationSearchTimer = setTimeout(resetClassificationPageAndLoad, 250);
});
$("#close-detail").addEventListener("click", () => closeDetail());
$("#manual-review-prev").addEventListener("click", () => { if (state.manualReviewPage > 0) { state.manualReviewPage -= 1; loadManualReview(); } });
$("#manual-review-next").addEventListener("click", () => { if ((state.manualReviewPage + 1) * state.pageSize < state.manualReviewTotal) { state.manualReviewPage += 1; loadManualReview(); } });
$("#fault-lab-kind").addEventListener("change", renderFaultLabComposer);
$("#fault-lab-missing-field").addEventListener("change", renderFaultLabComposer);
$("#fault-lab-type-field").addEventListener("change", () => {
  $("#fault-lab-type-value").value = $("#fault-lab-type-field").value === "amt" ? "abc" : "not-a-number";
  renderFaultLabComposer();
});
$("#fault-lab-type-value").addEventListener("input", renderFaultLabComposer);
$("#fault-lab-invalid-value").addEventListener("change", renderFaultLabComposer);
$("#fault-lab-leak-value").addEventListener("change", renderFaultLabComposer);
$("#fault-lab-json").addEventListener("input", renderFaultLabComposer);
renderFaultLabComposer();
window.addEventListener("popstate", () => {
  if (state.detailRouteActive) closeDetail(false);
});
window.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && $("#detail-panel").classList.contains("open")) closeDetail();
});
const resetCasePageAndLoad = () => { state.page = 0; void loadCases(); };
["risk-filter", "status-filter"].forEach((id) => {
  $(`#${id}`).addEventListener("change", () => {
    renderCases();
    resetCasePageAndLoad();
  });
});
["score-filter", "received-from-filter", "received-to-filter", "evidence-filter", "sort-filter"]
  .forEach((id) => $(`#${id}`).addEventListener("change", resetCasePageAndLoad));
$("#review-filter-reset").addEventListener("click", () => {
  ["search-input", "risk-filter", "status-filter", "score-filter", "received-from-filter", "received-to-filter", "evidence-filter"]
    .forEach((id) => { $(`#${id}`).value = ""; });
  $("#sort-filter").value = "newest";
  resetCasePageAndLoad();
});
["classification-filter", "classification-status-filter", "classification-stream-filter", "classification-merchant-filter", "classification-score-filter", "classification-sort-filter"]
  .forEach((id) => $(`#${id}`).addEventListener("change", resetClassificationPageAndLoad));
$("#classification-filter-reset").addEventListener("click", () => {
  ["classification-search", "classification-filter", "classification-status-filter", "classification-stream-filter", "classification-merchant-filter", "classification-score-filter"]
    .forEach((id) => { $(`#${id}`).value = ""; });
  $("#classification-sort-filter").value = "newest";
  resetClassificationPageAndLoad();
});
function downloadCsv(filename, columns, rows) {
  const csv = [columns, ...rows]
    .map((row) => row.map((value) => `"${String(value ?? "").replaceAll('"', '""')}"`).join(","))
    .join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

$("#export-button").addEventListener("click", () => {
  const columns = ["case_id", "txn_id", "risk_level", "confidence", "status"];
  const rows = state.cases.map((item) => [
    item.case_id, item.txn_id, item.risk_level, item.calibrated_prob, item.status,
  ]);
  downloadCsv("fraud-cases.csv", columns, rows);
});
$("#export-classifications").addEventListener("click", () => {
  const columns = ["case_id", "transaction_id", "merchant", "category", "risk_level", "model_probability", "decision", "status", "reviewer", "role", "note", "amount", "city", "region", "decided_at"];
  const rows = state.classifications.map((item) => [
    item.case_id, item.txn_id, item.merchant, item.category, item.risk_level,
    item.calibrated_prob, decisionLabel(item.action), item.status, item.actor,
    item.role, item.note, item.amount, item.city, item.region, item.decided_at,
  ]);
  downloadCsv("manual-classifications.csv", columns, rows);
});
void restoreSession();
