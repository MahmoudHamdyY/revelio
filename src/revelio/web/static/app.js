(() => {
  const TYPE_COLORS = {
    Session: "#818cf8",
    Turn: "#38bdf8",
    Decision: "#fbbf24",
    Concept: "#34d399",
  };

  const TYPE_RADIUS = {
    Session: 15,
    Decision: 12,
    Concept: 11,
    Turn: 9,
  };

  const state = {
    tab: "graph",
    searchMode: "hybrid",
    query: "",
    workspace: "",
    decisionStatus: "",
    activeTypes: new Set(["Session", "Turn", "Decision", "Concept"]),
    nodes: [],
    edges: [],
    matchedIds: new Set(),
    selectedNodeId: null,
    hoveredNodeId: null,
    showRaw: false,
    currentDetail: null,
    // Camera transform
    tx: 0,
    ty: 0,
    scale: 1,
    draggingNode: null,
    panning: false,
    lastMouse: { x: 0, y: 0 },
  };

  const els = {
    canvas: document.getElementById("graph-canvas"),
    graphEmpty: document.getElementById("graph-empty"),
    searchForm: document.getElementById("search-form"),
    searchInput: document.getElementById("search-input"),
    clearSearchBtn: document.getElementById("clear-search-btn"),
    workspaceSelect: document.getElementById("workspace-select"),
    statsPill: document.getElementById("stats-pill"),
    resultsPanel: document.getElementById("results-panel"),
    resultsTitle: document.getElementById("results-title"),
    resultsList: document.getElementById("results-list"),
    closeResultsBtn: document.getElementById("close-results-btn"),
    inspectorPanel: document.getElementById("inspector-panel"),
    inspectorBody: document.getElementById("inspector-body"),
    inspBadge: document.getElementById("insp-badge"),
    inspStatus: document.getElementById("insp-status"),
    toggleRawBtn: document.getElementById("toggle-raw-btn"),
    closeInspectorBtn: document.getElementById("close-inspector-btn"),
    sessionsContainer: document.getElementById("sessions-container"),
    decisionsContainer: document.getElementById("decisions-container"),
    timelineContainer: document.getElementById("timeline-container"),
  };

  const ctx = els.canvas.getContext("2d");

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function apiGet(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  function activeTypesParam() {
    return Array.from(state.activeTypes).join(",");
  }

  // ---------------------------------------------------------------------------
  // Data loading
  // ---------------------------------------------------------------------------

  async function loadStats() {
    const data = await apiGet("/api/stats");
    const c = data.counts || {};
    els.statsPill.textContent =
      `${data.total_nodes} nodes · ${data.edges} edges · ${c.Decision || 0} decisions`;

    const current = els.workspaceSelect.value;
    els.workspaceSelect.innerHTML = `<option value="">All Workspaces</option>`;
    for (const ws of data.workspaces || []) {
      const opt = document.createElement("option");
      opt.value = ws;
      const parts = ws.split("/").filter(Boolean);
      opt.textContent = parts.slice(-2).join("/") || ws;
      opt.title = ws;
      els.workspaceSelect.appendChild(opt);
    }
    els.workspaceSelect.value = current;
  }

  async function loadGraph() {
    const params = new URLSearchParams();
    if (state.workspace) params.set("workspace", state.workspace);
    if (state.activeTypes.size < 4) params.set("types", activeTypesParam());
    if (state.query) {
      params.set("q", state.query);
      params.set("mode", state.searchMode);
    }

    const data = await apiGet(`/api/graph?${params.toString()}`);
    const prevPos = new Map(state.nodes.map((n) => [n.id, { x: n.x, y: n.y }]));
    const w = els.canvas.clientWidth || 900;
    const h = els.canvas.clientHeight || 600;

    state.nodes = (data.nodes || []).map((n, idx) => {
      const old = prevPos.get(n.id);
      const angle = (idx / Math.max(data.nodes.length, 1)) * Math.PI * 2;
      const spread = Math.min(w, h) * 0.28;
      return {
        ...n,
        x: old ? old.x : w / 2 + Math.cos(angle) * spread + (Math.random() - 0.5) * 40,
        y: old ? old.y : h / 2 + Math.sin(angle) * spread + (Math.random() - 0.5) * 40,
        vx: 0,
        vy: 0,
      };
    });

    const nodeMap = new Map(state.nodes.map((n) => [n.id, n]));
    state.edges = (data.edges || [])
      .map((e) => ({ ...e, sourceNode: nodeMap.get(e.source), targetNode: nodeMap.get(e.target) }))
      .filter((e) => e.sourceNode && e.targetNode);

    state.matchedIds = new Set(data.matched_ids || []);
    els.graphEmpty.classList.toggle("hidden", state.nodes.length > 0);
  }

  async function runSearch() {
    if (!state.query) {
      els.resultsPanel.classList.add("hidden");
      els.clearSearchBtn.classList.add("hidden");
      await loadGraph();
      return;
    }

    els.clearSearchBtn.classList.remove("hidden");
    const params = new URLSearchParams({
      q: state.query,
      mode: state.searchMode,
      limit: "25",
    });
    if (state.workspace) params.set("workspace", state.workspace);
    if (state.activeTypes.size < 4) params.set("types", activeTypesParam());

    const data = await apiGet(`/api/search?${params.toString()}`);
    renderSearchResults(data.results || []);
    await loadGraph();
  }

  function renderSearchResults(results) {
    els.resultsPanel.classList.remove("hidden");
    els.resultsTitle.textContent = `Results (${results.length})`;
    if (!results.length) {
      els.resultsList.innerHTML = `<p class="result-snippet">No matches for "${esc(state.query)}".</p>`;
      return;
    }

    els.resultsList.innerHTML = results
      .map((r) => {
        const n = r.node;
        const why = (n.extra && (n.extra.why || n.extra.rationale)) || "";
        return `
          <div class="result-item" data-node-id="${esc(n.id)}">
            <div class="result-top">
              <span class="badge badge-${esc(n.type)}">${esc(n.type)}</span>
              <span class="status-pill">${esc(n.status)}</span>
            </div>
            <div class="result-title">${esc(n.title)}</div>
            <p class="result-snippet">${esc(r.snippet || n.description || "")}</p>
            ${why ? `<p class="result-snippet" style="margin-top:4px;color:#fde68a">Why: ${esc(why.slice(0, 120))}</p>` : ""}
          </div>
        `;
      })
      .join("");

    els.resultsList.querySelectorAll(".result-item").forEach((el) => {
      el.addEventListener("click", () => {
        const id = el.dataset.nodeId;
        openInspector(id);
        focusNodeInGraph(id);
      });
    });
  }

  async function openInspector(nodeId) {
    state.selectedNodeId = nodeId;
    state.showRaw = false;
    els.toggleRawBtn.textContent = "Raw OKF";
    const data = await apiGet(`/api/nodes/${encodeURIComponent(nodeId)}`);
    state.currentDetail = data;
    renderInspector();
    els.inspectorPanel.classList.remove("hidden");
  }

  function renderInspector() {
    const detail = state.currentDetail;
    if (!detail) return;
    const n = detail.node;
    els.inspBadge.className = `badge badge-${n.type}`;
    els.inspBadge.textContent = n.type;
    els.inspStatus.textContent = n.status || "active";

    if (state.showRaw) {
      els.inspectorBody.innerHTML = `
        <h3 class="insp-heading">${esc(n.title)}</h3>
        <div class="insp-id">${esc(n.file_path || n.id)}</div>
        <pre class="raw-pre">${esc(detail.raw_okf || "")}</pre>
      `;
      return;
    }

    const extra = n.extra || {};
    const sections = [];
    if (n.description) {
      sections.push(`<div class="insp-section"><h4>Summary</h4><div class="insp-box">${esc(n.description)}</div></div>`);
    }
    if (extra.why || extra.rationale) {
      sections.push(`<div class="insp-section"><h4>Why / Rationale</h4><div class="insp-box">${esc(extra.why || extra.rationale)}</div></div>`);
    }
    if (extra.outcome) {
      sections.push(`<div class="insp-section"><h4>Outcome</h4><div class="insp-box">${esc(extra.outcome)}</div></div>`);
    }
    if (Array.isArray(extra.alternatives) && extra.alternatives.length) {
      sections.push(
        `<div class="insp-section"><h4>Alternatives Considered</h4><div class="insp-box">${extra.alternatives
          .map((a) => `• ${esc(a)}`)
          .join("\n")}</div></div>`
      );
    }
    if (Array.isArray(extra.files) && extra.files.length) {
      sections.push(
        `<div class="insp-section"><h4>Files Touched</h4><div class="insp-box" style="font-family:var(--mono);font-size:12px">${extra.files
          .map((f) => esc(f))
          .join("\n")}</div></div>`
      );
    }
    if (n.body) {
      sections.push(`<div class="insp-section"><h4>Full Note</h4><div class="insp-box">${esc(n.body)}</div></div>`);
    }

    const allEdges = [...(detail.edges.outgoing || []), ...(detail.edges.incoming || [])];
    if (allEdges.length) {
      const linkHtml = allEdges
        .map(
          (e) => `
            <button type="button" class="link-btn" data-jump-id="${esc(e.id)}">
              <span>${e.direction === "outgoing" ? "→" : "←"} <strong>${esc(e.title)}</strong></span>
              <span class="rel-tag">${esc(e.relation)}</span>
            </button>
          `
        )
        .join("");
      sections.push(`<div class="insp-section"><h4>Graph Connections (${allEdges.length})</h4>${linkHtml}</div>`);
    }

    els.inspectorBody.innerHTML = `
      <h3 class="insp-heading">${esc(n.title)}</h3>
      <div class="insp-id">
        ${esc(n.id)}<br/>
        Updated: ${esc((n.updated_at || "").slice(0, 19).replace("T", " "))}
        ${n.workspace ? `<br/>Workspace: ${esc(n.workspace)}` : ""}
      </div>
      ${sections.join("")}
    `;

    els.inspectorBody.querySelectorAll("[data-jump-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.dataset.jumpId;
        openInspector(targetId);
        focusNodeInGraph(targetId);
      });
    });
  }

  async function loadSessions() {
    const params = new URLSearchParams();
    if (state.workspace) params.set("workspace", state.workspace);
    const data = await apiGet(`/api/sessions?${params.toString()}`);
    const sessions = data.sessions || [];
    if (!sessions.length) {
      els.sessionsContainer.innerHTML = `<div class="card"><p class="meta-line">No sessions recorded yet.</p></div>`;
      return;
    }

    els.sessionsContainer.innerHTML = sessions
      .map((item) => {
        const s = item.session;
        const turnsHtml = (item.turns || [])
          .map(
            (t) => `
              <div class="turn-item" data-open-id="${esc(t.id)}">
                <strong>${esc(t.title)} <span style="color:var(--muted);font-weight:400">(${esc((t.created_at || "").slice(0, 16).replace("T", " "))})</span></strong>
                <p>${esc(t.description || "")}</p>
                ${t.extra && t.extra.why ? `<p style="color:#fde68a">Why: ${esc(t.extra.why)}</p>` : ""}
              </div>
            `
          )
          .join("");
        const decHtml = (item.decisions || [])
          .map(
            (d) =>
              `<button type="button" class="link-btn" data-open-id="${esc(d.id)}"><span>★ ${esc(d.title)}</span><span class="status-pill">${esc(d.status)}</span></button>`
          )
          .join("");

        return `
          <article class="card">
            <div class="card-header">
              <div>
                <h3>${esc(s.title)}</h3>
                <div class="meta-line">${esc(s.id)} · ${item.turn_count} turns · ${item.decision_count} decisions · ${esc(s.workspace || "")}</div>
              </div>
              <button type="button" class="ghost-btn small" data-open-id="${esc(s.id)}">Inspect</button>
            </div>
            ${turnsHtml || `<p class="meta-line">No turns logged in this session yet.</p>`}
            ${decHtml ? `<div style="margin-top:10px">${decHtml}</div>` : ""}
          </article>
        `;
      })
      .join("");

    els.sessionsContainer.querySelectorAll("[data-open-id]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.openId));
    });
  }

  async function loadDecisions() {
    const params = new URLSearchParams();
    if (state.workspace) params.set("workspace", state.workspace);
    if (state.decisionStatus) params.set("status", state.decisionStatus);
    const data = await apiGet(`/api/decisions?${params.toString()}`);
    const decisions = data.decisions || [];
    if (!decisions.length) {
      els.decisionsContainer.innerHTML = `<div class="card"><p class="meta-line">No decisions matching this filter.</p></div>`;
      return;
    }

    els.decisionsContainer.innerHTML = decisions
      .map((d) => {
        const extra = d.extra || {};
        return `
          <article class="card" style="cursor:pointer" data-open-id="${esc(d.id)}">
            <div class="card-header">
              <span class="badge badge-Decision">Decision</span>
              <span class="status-pill">${esc(d.status)}</span>
            </div>
            <h3 style="margin-bottom:6px">${esc(d.title)}</h3>
            <p class="result-snippet" style="margin-bottom:8px">${esc(extra.outcome || d.description || "")}</p>
            ${extra.rationale ? `<p class="result-snippet" style="color:#fde68a"><strong>Why:</strong> ${esc(extra.rationale)}</p>` : ""}
            <div class="meta-line" style="margin-top:10px;margin-bottom:0">${esc((d.created_at || "").slice(0, 10))} · ${esc(d.id)}</div>
          </article>
        `;
      })
      .join("");

    els.decisionsContainer.querySelectorAll("[data-open-id]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.openId));
    });
  }

  async function loadTimeline() {
    const data = await apiGet("/api/log");
    const lines = (data.log_markdown || "").split("\n");
    const html = [];
    let inList = false;
    for (const raw of lines) {
      const line = raw.trim();
      if (!line) continue;
      if (line.startsWith("# ")) {
        if (inList) { html.push("</ul>"); inList = false; }
        html.push(`<h1>${esc(line.slice(2))}</h1>`);
      } else if (line.startsWith("## ")) {
        if (inList) { html.push("</ul>"); inList = false; }
        html.push(`<h2>${esc(line.slice(3))}</h2>`);
      } else if (line.startsWith("- ")) {
        if (!inList) { html.push("<ul>"); inList = true; }
        const rendered = esc(line.slice(2))
          .replace(/`([^`]+)`/g, "<code>$1</code>")
          .replace(/\[([^\]]+)\]\(([^)]+)\)/g, "<strong>$1</strong>");
        html.push(`<li>${rendered}</li>`);
      } else {
        if (inList) { html.push("</ul>"); inList = false; }
        html.push(`<p>${esc(line)}</p>`);
      }
    }
    if (inList) html.push("</ul>");
    els.timelineContainer.innerHTML = html.join("\n") || "<p>No log entries yet.</p>";
  }

  // ---------------------------------------------------------------------------
  // Force-directed graph renderer (HTML5 Canvas, zero dependencies)
  // ---------------------------------------------------------------------------

  function resizeCanvas() {
    const dpr = window.devicePixelRatio || 1;
    const rect = els.canvas.getBoundingClientRect();
    els.canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    els.canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function screenToWorld(sx, sy) {
    return {
      x: (sx - state.tx) / state.scale,
      y: (sy - state.ty) / state.scale,
    };
  }

  function focusNodeInGraph(nodeId) {
    const target = state.nodes.find((n) => n.id === nodeId);
    if (!target) return;
    const w = els.canvas.clientWidth || 800;
    const h = els.canvas.clientHeight || 600;
    state.scale = Math.max(state.scale, 1.15);
    state.tx = w / 2 - target.x * state.scale;
    state.ty = h / 2 - target.y * state.scale;
  }

  function resetCamera() {
    state.scale = 1;
    state.tx = 0;
    state.ty = 0;
  }

  function stepPhysics() {
    const nodes = state.nodes;
    const edges = state.edges;
    if (!nodes.length) return;

    const w = els.canvas.clientWidth || 900;
    const h = els.canvas.clientHeight || 600;
    const cx = w / 2;
    const cy = h / 2;

    // Pairwise repulsion
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        const distSq = dx * dx + dy * dy + 25;
        const dist = Math.sqrt(distSq);
        const force = 2600 / distSq;
        dx = (dx / dist) * force;
        dy = (dy / dist) * force;
        a.vx -= dx;
        a.vy -= dy;
        b.vx += dx;
        b.vy += dy;
      }
      // Gentle center gravity
      a.vx += (cx - a.x) * 0.0022;
      a.vy += (cy - a.y) * 0.0022;
    }

    // Spring attraction along edges
    for (const e of edges) {
      const a = e.sourceNode;
      const b = e.targetNode;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const ideal = e.relation === "IN_SESSION" ? 105 : 135;
      const pull = (dist - ideal) * 0.018;
      const fx = (dx / dist) * pull;
      const fy = (dy / dist) * pull;
      a.vx += fx;
      a.vy += fy;
      b.vx -= fx;
      b.vy -= fy;
    }

    for (const n of nodes) {
      if (state.draggingNode === n) {
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      n.vx *= 0.84;
      n.vy *= 0.84;
      n.x += Math.max(-14, Math.min(14, n.vx));
      n.y += Math.max(-14, Math.min(14, n.vy));
    }
  }

  function drawGraph() {
    const w = els.canvas.clientWidth;
    const h = els.canvas.clientHeight;
    ctx.clearRect(0, 0, w, h);

    ctx.save();
    ctx.translate(state.tx, state.ty);
    ctx.scale(state.scale, state.scale);

    const activeNeighbors = new Set();
    if (state.selectedNodeId) {
      activeNeighbors.add(state.selectedNodeId);
      for (const e of state.edges) {
        if (e.source === state.selectedNodeId) activeNeighbors.add(e.target);
        if (e.target === state.selectedNodeId) activeNeighbors.add(e.source);
      }
    }

    const hasSearch = state.matchedIds.size > 0;

    // Draw edges
    for (const e of state.edges) {
      const a = e.sourceNode;
      const b = e.targetNode;
      const isHighlighted =
        state.selectedNodeId &&
        (e.source === state.selectedNodeId || e.target === state.selectedNodeId);

      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.strokeStyle = isHighlighted ? "rgba(56, 189, 248, 0.78)" : "rgba(148, 163, 184, 0.22)";
      ctx.lineWidth = isHighlighted ? 1.8 : 1;
      ctx.stroke();

      // Arrowhead near target
      const angle = Math.atan2(b.y - a.y, b.x - a.x);
      const r = (TYPE_RADIUS[b.type] || 10) + 4;
      const ax = b.x - Math.cos(angle) * r;
      const ay = b.y - Math.sin(angle) * r;
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.lineTo(ax - 7 * Math.cos(angle - 0.35), ay - 7 * Math.sin(angle - 0.35));
      ctx.lineTo(ax - 7 * Math.cos(angle + 0.35), ay - 7 * Math.sin(angle + 0.35));
      ctx.closePath();
      ctx.fillStyle = isHighlighted ? "rgba(56, 189, 248, 0.85)" : "rgba(148, 163, 184, 0.32)";
      ctx.fill();

      if (isHighlighted && state.scale >= 0.75) {
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2;
        ctx.font = "10px ui-monospace, monospace";
        ctx.fillStyle = "rgba(186, 230, 253, 0.9)";
        ctx.textAlign = "center";
        ctx.fillText(e.relation, mx, my - 4);
      }
    }

    // Draw nodes
    for (const n of state.nodes) {
      const r = TYPE_RADIUS[n.type] || 10;
      const color = TYPE_COLORS[n.type] || "#94a3b8";
      const isSelected = n.id === state.selectedNodeId;
      const isHovered = n.id === state.hoveredNodeId;
      const isMatched = state.matchedIds.has(n.id);

      let alpha = 1.0;
      if (state.selectedNodeId && !activeNeighbors.has(n.id)) alpha = 0.22;
      else if (hasSearch && !isMatched && !isSelected) alpha = 0.28;

      ctx.save();
      ctx.globalAlpha = alpha;

      if (isSelected || isMatched || isHovered) {
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 5, 0, Math.PI * 2);
        ctx.fillStyle = isMatched ? "rgba(251, 191, 36, 0.28)" : "rgba(56, 189, 248, 0.25)";
        ctx.fill();
      }

      ctx.beginPath();
      ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = isSelected ? 2.5 : 1.2;
      ctx.strokeStyle = isSelected ? "#ffffff" : "#0b0f19";
      ctx.stroke();

      // Label
      const showLabel =
        state.scale >= 0.72 || isSelected || isHovered || isMatched || n.type === "Session" || n.type === "Decision";
      if (showLabel) {
        const text = n.title.length > 32 ? n.title.slice(0, 31) + "…" : n.title;
        ctx.font = isSelected ? "600 12px -apple-system, sans-serif" : "11px -apple-system, sans-serif";
        ctx.fillStyle = "#e5edf8";
        ctx.textAlign = "center";
        ctx.fillText(text, n.x, n.y + r + 14);
      }
      ctx.restore();
    }

    ctx.restore();
  }

  function hitTest(sx, sy) {
    const p = screenToWorld(sx, sy);
    for (let i = state.nodes.length - 1; i >= 0; i--) {
      const n = state.nodes[i];
      const r = (TYPE_RADIUS[n.type] || 10) + 5;
      const dx = p.x - n.x;
      const dy = p.y - n.y;
      if (dx * dx + dy * dy <= r * r) return n;
    }
    return null;
  }

  function animate() {
    if (state.tab === "graph") {
      stepPhysics();
      drawGraph();
    }
    requestAnimationFrame(animate);
  }

  // ---------------------------------------------------------------------------
  // Event bindings
  // ---------------------------------------------------------------------------

  els.canvas.addEventListener("mousedown", (ev) => {
    const rect = els.canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    const hit = hitTest(sx, sy);
    state.lastMouse = { x: ev.clientX, y: ev.clientY };
    if (hit) {
      state.draggingNode = hit;
      openInspector(hit.id);
    } else {
      state.panning = true;
    }
  });

  window.addEventListener("mousemove", (ev) => {
    const rect = els.canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;

    if (state.draggingNode) {
      const p = screenToWorld(sx, sy);
      state.draggingNode.x = p.x;
      state.draggingNode.y = p.y;
      return;
    }
    if (state.panning) {
      state.tx += ev.clientX - state.lastMouse.x;
      state.ty += ev.clientY - state.lastMouse.y;
      state.lastMouse = { x: ev.clientX, y: ev.clientY };
      return;
    }
    if (state.tab === "graph") {
      const hit = hitTest(sx, sy);
      state.hoveredNodeId = hit ? hit.id : null;
      els.canvas.style.cursor = hit ? "pointer" : "grab";
    }
  });

  window.addEventListener("mouseup", () => {
    state.draggingNode = null;
    state.panning = false;
  });

  els.canvas.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      const rect = els.canvas.getBoundingClientRect();
      const sx = ev.clientX - rect.left;
      const sy = ev.clientY - rect.top;
      const zoom = ev.deltaY < 0 ? 1.12 : 0.89;
      const nextScale = Math.max(0.25, Math.min(3.5, state.scale * zoom));
      state.tx = sx - ((sx - state.tx) / state.scale) * nextScale;
      state.ty = sy - ((sy - state.ty) / state.scale) * nextScale;
      state.scale = nextScale;
    },
    { passive: false }
  );

  document.getElementById("zoom-in-btn").addEventListener("click", () => {
    state.scale = Math.min(3.5, state.scale * 1.2);
  });
  document.getElementById("zoom-out-btn").addEventListener("click", () => {
    state.scale = Math.max(0.25, state.scale * 0.82);
  });
  document.getElementById("reset-view-btn").addEventListener("click", resetCamera);

  els.searchForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    state.query = els.searchInput.value.trim();
    runSearch();
  });

  els.clearSearchBtn.addEventListener("click", () => {
    els.searchInput.value = "";
    state.query = "";
    runSearch();
  });

  els.closeResultsBtn.addEventListener("click", () => {
    els.resultsPanel.classList.add("hidden");
  });

  els.closeInspectorBtn.addEventListener("click", () => {
    els.inspectorPanel.classList.add("hidden");
    state.selectedNodeId = null;
  });

  els.toggleRawBtn.addEventListener("click", () => {
    state.showRaw = !state.showRaw;
    els.toggleRawBtn.textContent = state.showRaw ? "Formatted" : "Raw OKF";
    renderInspector();
  });

  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.searchMode = btn.dataset.mode;
      if (state.query) runSearch();
    });
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.tab = btn.dataset.tab;
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      document.getElementById(`view-${state.tab}`).classList.add("active");
      if (state.tab === "graph") {
        resizeCanvas();
        loadGraph();
      } else if (state.tab === "sessions") {
        loadSessions();
      } else if (state.tab === "decisions") {
        loadDecisions();
      } else if (state.tab === "timeline") {
        loadTimeline();
      }
    });
  });

  document.querySelectorAll("#type-filters input").forEach((cb) => {
    cb.addEventListener("change", () => {
      if (cb.checked) state.activeTypes.add(cb.value);
      else state.activeTypes.delete(cb.value);
      if (state.query) runSearch();
      else loadGraph();
    });
  });

  els.workspaceSelect.addEventListener("change", () => {
    state.workspace = els.workspaceSelect.value;
    if (state.tab === "graph") loadGraph();
    else if (state.tab === "sessions") loadSessions();
    else if (state.tab === "decisions") loadDecisions();
    if (state.query) runSearch();
  });

  document.querySelectorAll("[data-dec-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-dec-status]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.decisionStatus = btn.dataset.decStatus;
      loadDecisions();
    });
  });

  window.addEventListener("keydown", (ev) => {
    if (ev.key === "/" && document.activeElement !== els.searchInput) {
      ev.preventDefault();
      els.searchInput.focus();
    } else if (ev.key === "Escape") {
      els.inspectorPanel.classList.add("hidden");
      state.selectedNodeId = null;
    }
  });

  // Side panels resize the stage without resizing the window, so track the canvas itself.
  new ResizeObserver(resizeCanvas).observe(els.canvas);

  // Boot
  resizeCanvas();
  loadStats().then(loadGraph).then(() => requestAnimationFrame(animate));
})();
