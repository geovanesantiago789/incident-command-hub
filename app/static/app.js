"use strict";

const ALLOWED_TRANSITIONS = {
  OPEN: [
    { target: "ACKNOWLEDGED", label: "Reconhecer (ACK)", style: "btn-secondary" },
    { target: "MITIGATED", label: "Marcar Mitigado", style: "btn-warning" },
  ],
  ACKNOWLEDGED: [
    { target: "MITIGATED", label: "Marcar Mitigado", style: "btn-warning" },
    { target: "RESOLVED", label: "Encerrar (RESOLVED)", style: "btn-primary" },
  ],
  MITIGATED: [
    { target: "RESOLVED", label: "Encerrar (RESOLVED)", style: "btn-primary" },
  ],
  RESOLVED: [],
};

const state = {
  services: [],
  incidents: [],
  selectedIncidentId: null,
  currentPostmortem: null,
};

function showToast(message, isError = false) {
  const banner = document.getElementById("toastBanner");
  banner.textContent = message;
  banner.style.borderColor = isError ? "var(--danger)" : "var(--accent)";
  banner.classList.remove("hidden");
  window.clearTimeout(showToast._timer);
  showToast._timer = window.setTimeout(() => {
    banner.classList.add("hidden");
  }, 3600);
}

async function apiRequest(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const problem = await response.json();
      detail = problem.detail || problem.title || detail;
    } catch (_err) {
      // ignore non-json fallback
    }
    throw new Error(detail);
  }
  return response.json();
}

function formatDateTime(isoText) {
  if (!isoText) return "--";
  const dt = new Date(isoText);
  return dt.toLocaleString("pt-BR", { timeZone: "UTC" }) + " UTC";
}

function renderOverview(overview) {
  document.getElementById("kpiActiveCount").textContent = String(overview.active_incidents_count);
  document.getElementById("kpiSev1Hint").textContent =
    `${overview.active_sev1_count} incidente(s) SEV1 em aberto`;
  document.getElementById("kpiMtta").textContent = `${overview.mtta_avg_minutes.toFixed(1)} min`;
  document.getElementById("kpiMttr").textContent = `${overview.mttr_avg_minutes.toFixed(1)} min`;
  document.getElementById("kpiResolvedHint").textContent =
    `${overview.resolved_incidents_count} resolvido(s) com RCA`;
  document.getElementById("kpiGlobalBudget").textContent =
    `${overview.global_error_budget_avg_pct.toFixed(1)}%`;
  document.getElementById("kpiCriticalBurnHint").textContent =
    `${overview.critical_burn_services_count} serviço(s) em burn >= 14.4x`;

  const pill = document.getElementById("systemStatusPill");
  if (overview.critical_burn_services_count > 0 || overview.active_sev1_count > 0) {
    pill.textContent = "ALERTA: BURN CRÍTICO DE SLO";
    pill.className = "status-pill burn-CRITICAL_BURN";
  } else if (overview.active_incidents_count > 0) {
    pill.textContent = "OPERAÇÃO EM MITIGAÇÃO";
    pill.className = "status-pill burn-FAST_BURN";
  } else {
    pill.textContent = "SLO ESTÁVEL";
    pill.className = "status-pill burn-HEALTHY";
  }

  state.services = overview.services;
  renderServicesTable(overview.services);
  renderBurnSvgChart(overview.services);
  populateServiceSelect(overview.services);
}

function renderServicesTable(services) {
  const tbody = document.getElementById("servicesTableBody");
  tbody.replaceChildren();

  for (const svc of services) {
    const tr = document.createElement("tr");

    const tdName = document.createElement("td");
    const strong = document.createElement("strong");
    strong.textContent = svc.display_name;
    const sub = document.createElement("div");
    sub.className = "kpi-meta";
    sub.textContent = `${svc.slug} • ${svc.tier} • ${svc.owner_squad}`;
    tdName.append(strong, sub);

    const tdSlo = document.createElement("td");
    tdSlo.textContent = `${svc.slo_target_pct.toFixed(2)}%`;

    const tdAvail = document.createElement("td");
    tdAvail.textContent = `${svc.availability_30d_pct.toFixed(3)}%`;

    const tdBudget = document.createElement("td");
    const bar = document.createElement("span");
    bar.className = "budget-bar";
    const fill = document.createElement("span");
    fill.className = "budget-fill";
    fill.style.width = `${Math.min(100, Math.max(0, svc.error_budget_remaining_pct))}%`;
    fill.style.background =
      svc.error_budget_remaining_pct < 30
        ? "var(--danger)"
        : svc.error_budget_remaining_pct < 65
          ? "var(--warning)"
          : "var(--success)";
    bar.appendChild(fill);
    const pctText = document.createElement("span");
    pctText.textContent = `${svc.error_budget_remaining_pct.toFixed(1)}%`;
    tdBudget.append(bar, pctText);

    const tdBurn = document.createElement("td");
    const burnBadge = document.createElement("span");
    burnBadge.className = `badge burn-${svc.burn_health}`;
    burnBadge.textContent = `${svc.burn_rate_1h.toFixed(1)}x`;
    tdBurn.appendChild(burnBadge);

    const tdLat = document.createElement("td");
    tdLat.textContent = `${svc.latency_p95_ms} ms`;

    tr.append(tdName, tdSlo, tdAvail, tdBudget, tdBurn, tdLat);
    tbody.appendChild(tr);
  }
}

function renderBurnSvgChart(services) {
  const container = document.getElementById("burnChartContainer");
  container.replaceChildren();
  if (!services.length) return;

  const svgNs = "http://www.w3.org/2000/svg";
  const width = 520;
  const rowHeight = 42;
  const topPad = 28;
  const leftPad = 148;
  const chartWidth = 310;
  const height = topPad + services.length * rowHeight + 24;
  const maxBurn = Math.max(20, ...services.map((s) => s.burn_rate_1h));

  const svg = document.createElementNS(svgNs, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", "100%");
  svg.setAttribute("height", String(height));

  const thresholds = [
    { value: 6.0, label: "6x Warn", color: "#fbbf24" },
    { value: 14.4, label: "14.4x Page", color: "#f87171" },
  ];

  for (const th of thresholds) {
    const x = leftPad + (th.value / maxBurn) * chartWidth;
    const line = document.createElementNS(svgNs, "line");
    line.setAttribute("x1", String(x));
    line.setAttribute("x2", String(x));
    line.setAttribute("y1", String(topPad - 8));
    line.setAttribute("y2", String(height - 14));
    line.setAttribute("stroke", th.color);
    line.setAttribute("stroke-dasharray", "4 3");
    line.setAttribute("stroke-width", "1.3");
    svg.appendChild(line);

    const txt = document.createElementNS(svgNs, "text");
    txt.setAttribute("x", String(x));
    txt.setAttribute("y", "14");
    txt.setAttribute("fill", th.color);
    txt.setAttribute("font-size", "10");
    txt.setAttribute("text-anchor", "middle");
    txt.textContent = th.label;
    svg.appendChild(txt);
  }

  services.forEach((svc, idx) => {
    const y = topPad + idx * rowHeight;

    const label = document.createElementNS(svgNs, "text");
    label.setAttribute("x", String(leftPad - 10));
    label.setAttribute("y", String(y + 16));
    label.setAttribute("fill", "currentColor");
    label.setAttribute("font-size", "11");
    label.setAttribute("text-anchor", "end");
    label.textContent = svc.slug;
    svg.appendChild(label);

    const bgRect = document.createElementNS(svgNs, "rect");
    bgRect.setAttribute("x", String(leftPad));
    bgRect.setAttribute("y", String(y + 3));
    bgRect.setAttribute("width", String(chartWidth));
    bgRect.setAttribute("height", "18");
    bgRect.setAttribute("rx", "5");
    bgRect.setAttribute("fill", "rgba(148, 163, 184, 0.14)");
    svg.appendChild(bgRect);

    const barW = Math.max(4, (Math.min(svc.burn_rate_1h, maxBurn) / maxBurn) * chartWidth);
    const barColor =
      svc.burn_rate_1h >= 14.4
        ? "#f87171"
        : svc.burn_rate_1h >= 6.0
          ? "#fbbf24"
          : "#4ade80";

    const bar = document.createElementNS(svgNs, "rect");
    bar.setAttribute("x", String(leftPad));
    bar.setAttribute("y", String(y + 3));
    bar.setAttribute("width", String(barW));
    bar.setAttribute("height", "18");
    bar.setAttribute("rx", "5");
    bar.setAttribute("fill", barColor);
    svg.appendChild(bar);

    const valTxt = document.createElementNS(svgNs, "text");
    valTxt.setAttribute("x", String(leftPad + chartWidth + 8));
    valTxt.setAttribute("y", String(y + 16));
    valTxt.setAttribute("fill", "currentColor");
    valTxt.setAttribute("font-size", "11");
    valTxt.textContent = `${svc.burn_rate_1h.toFixed(1)}x`;
    svg.appendChild(valTxt);
  });

  container.appendChild(svg);
}

function populateServiceSelect(services) {
  const select = document.getElementById("createServiceSelect");
  const previous = select.value;
  select.replaceChildren();
  for (const svc of services) {
    const opt = document.createElement("option");
    opt.value = svc.slug;
    opt.textContent = `${svc.display_name} (${svc.slug})`;
    select.appendChild(opt);
  }
  if (previous) select.value = previous;
}

function renderIncidentList(incidents) {
  state.incidents = incidents;
  document.getElementById("incidentCountBadge").textContent = String(incidents.length);
  const listEl = document.getElementById("incidentList");
  listEl.replaceChildren();

  if (!incidents.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "Nenhum incidente corresponde aos filtros selecionados.";
    listEl.appendChild(empty);
    return;
  }

  for (const inc of incidents) {
    const card = document.createElement("div");
    card.className = "incident-item" + (inc.id === state.selectedIncidentId ? " active" : "");
    card.addEventListener("click", () => selectIncident(inc.id));

    const top = document.createElement("div");
    top.className = "incident-item-top";

    const badges = document.createElement("div");
    badges.className = "detail-badges";
    const sev = document.createElement("span");
    sev.className = `badge sev-${inc.severity}`;
    sev.textContent = inc.severity;
    const st = document.createElement("span");
    st.className = `badge st-${inc.status}`;
    st.textContent = inc.status;
    badges.append(sev, st);

    const svcTag = document.createElement("span");
    svcTag.className = "mono-tag";
    svcTag.textContent = inc.service_slug;
    top.append(badges, svcTag);

    const title = document.createElement("h3");
    title.textContent = inc.title;

    const meta = document.createElement("div");
    meta.className = "incident-item-meta";
    meta.textContent = `Commander: ${inc.commander} • Aberto em ${formatDateTime(inc.opened_at)}`;

    card.append(top, title, meta);
    listEl.appendChild(card);
  }
}

async function selectIncident(incidentId) {
  state.selectedIncidentId = incidentId;
  renderIncidentList(state.incidents);
  try {
    const detail = await apiRequest(`/api/v1/incidents/${encodeURIComponent(incidentId)}`);
    renderIncidentDetail(detail);
  } catch (err) {
    showToast(`Erro ao carregar incidente: ${err.message}`, true);
  }
}

function renderIncidentDetail(detail) {
  document.getElementById("incidentEmptyState").classList.add("hidden");
  document.getElementById("incidentDetailContent").classList.remove("hidden");

  document.getElementById("detailIdBadge").textContent = detail.id;
  const sevBadge = document.getElementById("detailSeverityBadge");
  sevBadge.textContent = detail.severity;
  sevBadge.className = `badge sev-${detail.severity}`;

  const stBadge = document.getElementById("detailStatusBadge");
  stBadge.textContent = detail.status;
  stBadge.className = `badge st-${detail.status}`;

  document.getElementById("detailTitle").textContent = detail.title;
  document.getElementById("detailMeta").textContent =
    `Commander: ${detail.commander} • Abertura: ${formatDateTime(detail.opened_at)}`;
  document.getElementById("detailSummary").textContent = detail.summary;

  document.getElementById("detailMtta").textContent =
    detail.mtta_minutes !== null ? `${detail.mtta_minutes} min` : "Pendente";
  document.getElementById("detailMttr").textContent =
    detail.mttr_minutes !== null ? `${detail.mttr_minutes} min` : "Em aberto";
  document.getElementById("detailService").textContent = detail.service_name;

  const rcaBox = document.getElementById("rootCauseBox");
  if (detail.root_cause) {
    rcaBox.classList.remove("hidden");
    document.getElementById("detailRootCause").textContent = detail.root_cause;
  } else {
    rcaBox.classList.add("hidden");
  }

  const transitionSection = document.getElementById("transitionSection");
  const buttonsWrap = document.getElementById("transitionButtons");
  buttonsWrap.replaceChildren();
  const transitions = ALLOWED_TRANSITIONS[detail.status] || [];

  if (!transitions.length) {
    transitionSection.classList.add("hidden");
  } else {
    transitionSection.classList.remove("hidden");
    for (const item of transitions) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `btn ${item.style}`;
      btn.textContent = item.label;
      btn.addEventListener("click", () => executeTransition(detail.id, item.target));
      buttonsWrap.appendChild(btn);
    }
  }

  const timelineList = document.getElementById("timelineList");
  timelineList.replaceChildren();
  for (const entry of [...detail.timeline].reverse()) {
    const li = document.createElement("li");
    li.className = "timeline-item";
    const timeDiv = document.createElement("div");
    timeDiv.className = "timeline-time";
    timeDiv.textContent = `${formatDateTime(entry.created_at)} • [${entry.entry_type}] • ${entry.author}`;
    const msgDiv = document.createElement("div");
    msgDiv.textContent = entry.message;
    li.append(timeDiv, msgDiv);
    timelineList.appendChild(li);
  }
}

async function executeTransition(incidentId, targetStatus) {
  const actor = document.getElementById("transitionActorInput").value.trim() || "Plantão SRE";
  const note = document.getElementById("transitionNoteInput").value.trim();
  const rootCause = document.getElementById("transitionRootCauseInput").value.trim();

  try {
    const updated = await apiRequest(`/api/v1/incidents/${encodeURIComponent(incidentId)}/transitions`, {
      method: "POST",
      body: JSON.stringify({
        target_status: targetStatus,
        actor,
        note,
        root_cause: rootCause || null,
      }),
    });
    document.getElementById("transitionNoteInput").value = "";
    document.getElementById("transitionRootCauseInput").value = "";
    showToast(`Incidente atualizado para ${targetStatus}.`);
    await refreshDashboard(updated.id);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function loadIncidentsWithFilters() {
  const params = new URLSearchParams();
  const statusVal = document.getElementById("statusFilter").value;
  const sevVal = document.getElementById("severityFilter").value;
  const searchVal = document.getElementById("searchInput").value.trim();
  if (statusVal) params.set("status", statusVal);
  if (sevVal) params.set("severity", sevVal);
  if (searchVal) params.set("search", searchVal);

  const query = params.toString() ? `?${params.toString()}` : "";
  const incidents = await apiRequest(`/api/v1/incidents${query}`);
  renderIncidentList(incidents);
  return incidents;
}

async function refreshDashboard(preferredIncidentId = null) {
  try {
    const [overview, incidents] = await Promise.all([
      apiRequest("/api/v1/dashboard/overview"),
      loadIncidentsWithFilters(),
    ]);
    renderOverview(overview);
    const targetId = preferredIncidentId || state.selectedIncidentId || (incidents[0] && incidents[0].id);
    if (targetId) {
      await selectIncident(targetId);
    }
  } catch (err) {
    showToast(`Falha ao sincronizar painel: ${err.message}`, true);
  }
}

function setupEventListeners() {
  document.getElementById("themeToggleBtn").addEventListener("click", () => {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    localStorage.setItem("sre_hub_theme", next);
  });

  document.getElementById("simulateSpikeBtn").addEventListener("click", async () => {
    try {
      const created = await apiRequest("/api/v1/simulate/spike", {
        method: "POST",
        body: JSON.stringify({ severity: "SEV1" }),
      });
      showToast(`Alerta crítico disparado: ${created.title}`);
      await refreshDashboard(created.id);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  const createModal = document.getElementById("createModal");
  document.getElementById("openCreateModalBtn").addEventListener("click", () => {
    createModal.classList.remove("hidden");
  });
  document.getElementById("closeCreateModalBtn").addEventListener("click", () => {
    createModal.classList.add("hidden");
  });

  document.getElementById("createIncidentForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const created = await apiRequest("/api/v1/incidents", {
        method: "POST",
        body: JSON.stringify({
            service_slug: document.getElementById("createServiceSelect").value,
            severity: document.getElementById("createSeveritySelect").value,
            commander: document.getElementById("createCommanderInput").value,
            title: document.getElementById("createTitleInput").value,
            summary: document.getElementById("createSummaryInput").value,
        }),
      });
      event.target.reset();
      document.getElementById("createCommanderInput").value = "SRE On-Call";
      createModal.classList.add("hidden");
      showToast(`Incidente ${created.id} declarado com sucesso.`);
      await refreshDashboard(created.id);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("addNoteForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.selectedIncidentId) return;
    try {
      const updated = await apiRequest(
        `/api/v1/incidents/${encodeURIComponent(state.selectedIncidentId)}/notes`,
        {
          method: "POST",
          body: JSON.stringify({
            author: document.getElementById("noteAuthorInput").value,
            message: document.getElementById("noteMessageInput").value,
          }),
        }
      );
      document.getElementById("noteMessageInput").value = "";
      renderIncidentDetail(updated);
      showToast("Evento adicionado à linha do tempo.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  const pmModal = document.getElementById("postmortemModal");
  document.getElementById("openPostmortemBtn").addEventListener("click", async () => {
    if (!state.selectedIncidentId) return;
    try {
      const pm = await apiRequest(
        `/api/v1/incidents/${encodeURIComponent(state.selectedIncidentId)}/postmortem`
      );
      state.currentPostmortem = pm;
      document.getElementById("postmortemContent").textContent = pm.markdown;
      pmModal.classList.remove("hidden");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("closePostmortemBtn").addEventListener("click", () => {
    pmModal.classList.add("hidden");
  });

  document.getElementById("copyPostmortemBtn").addEventListener("click", async () => {
    if (!state.currentPostmortem) return;
    await navigator.clipboard.writeText(state.currentPostmortem.markdown);
    showToast("Postmortem Markdown copiado para a área de transferência.");
  });

  document.getElementById("downloadPostmortemBtn").addEventListener("click", () => {
    if (!state.currentPostmortem) return;
    const blob = new Blob([state.currentPostmortem.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = state.currentPostmortem.filename;
    link.click();
    URL.revokeObjectURL(url);
  });

  document.getElementById("statusFilter").addEventListener("change", () => loadIncidentsWithFilters());
  document.getElementById("severityFilter").addEventListener("change", () => loadIncidentsWithFilters());
  document.getElementById("searchInput").addEventListener("input", () => loadIncidentsWithFilters());
}

document.addEventListener("DOMContentLoaded", () => {
  const savedTheme = localStorage.getItem("sre_hub_theme");
  if (savedTheme === "light" || savedTheme === "dark") {
    document.documentElement.setAttribute("data-theme", savedTheme);
  }
  setupEventListeners();
  refreshDashboard();
});
