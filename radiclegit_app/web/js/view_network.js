/* Network, Node (all 11 subcommands), Policies (seed/follow/block), Routing, Events, Logs, Debug, Stats, DB & Inbox */

window.RG = window.RG || {};
RG.views = RG.views || {};

RG.views.network = (function () {
  let subtab = "node"; // node | policies | routing | events | logs | db | inbox
  let eventSource = null;
  let eventsPaused = false;
  let eventLines = [];

  function setSubtab(tab) {
    subtab = tab;
  }

  function closeEventsStream() {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
  }

  async function render(container) {
    closeEventsStream();

    container.innerHTML = `
      <div class="subtabs">
        <button class="subtab ${subtab === "node" ? "active" : ""}" data-nt="node">Node &amp; Peers</button>
        <button class="subtab ${subtab === "policies" ? "active" : ""}" data-nt="policies">Seeding, Following &amp; Blocking</button>
        <button class="subtab ${subtab === "routing" ? "active" : ""}" data-nt="routing">Routing Table</button>
        <button class="subtab ${subtab === "events" ? "active" : ""}" data-nt="events">Live Events</button>
        <button class="subtab ${subtab === "logs" ? "active" : ""}" data-nt="logs">Logs, Debug &amp; Stats</button>
        <button class="subtab ${subtab === "db" ? "active" : ""}" data-nt="db">Node DB</button>
        <button class="subtab ${subtab === "inbox" ? "active" : ""}" data-nt="inbox">Inbox Notifications</button>
      </div>
      <div class="page-scroll" id="net-body"><div class="loading-state">Loading…</div></div>
    `;

    container.querySelectorAll("[data-nt]").forEach((t) => {
      t.onclick = () => {
        subtab = t.dataset.nt;
        render(container);
      };
    });

    const body = container.querySelector("#net-body");
    if (subtab === "node") await renderNode(body);
    else if (subtab === "policies") await renderPolicies(body);
    else if (subtab === "routing") await renderRouting(body);
    else if (subtab === "events") renderEvents(body);
    else if (subtab === "logs") await renderLogsDebugStats(body);
    else if (subtab === "db") await renderDb(body);
    else if (subtab === "inbox") await renderInbox(body);
  }

  async function renderNode(body) {
    const [st, inv, ncfg, addrs] = await Promise.all([
      RG.apiGet("/api/rad/node/status"),
      RG.apiGet("/api/rad/node/inventory"),
      RG.apiGet("/api/rad/node/config"),
      RG.apiGet("/api/rad/node/config", { addresses: "1" }),
    ]);

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Radicle Node Daemon
              <span class="badge ${st.running ? "badge-open" : "badge-danger"}">${st.running ? "RUNNING" : "STOPPED"}</span>
            </h3>
            ${st.nid ? `<div class="mono muted" style="margin-top:3px">NID: ${RG.esc(st.nid)}</div>` : ""}
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            ${st.running
              ? `<button class="btn btn-sm btn-danger" id="nd-stop">Stop Node (rad node stop)</button>`
              : `<button class="btn btn-sm btn-primary" id="nd-start">Start Node (rad node start)</button>`}
            <button class="btn btn-sm" id="nd-start-adv">Start with Options…</button>
            <button class="btn btn-sm" id="nd-ann-inv">Announce Inventory (rad sync -i)</button>
          </div>
        </div>
        <pre class="code-block">${RG.esc(st.raw || st.stderr || "Node is stopped.")}</pre>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Connect to Peer (<code>rad node connect</code>)</h3></div>
        <div class="form-row">
          <div class="form-group" style="flex:3"><label class="form-label">Peer Address (&lt;NID[@HOST:PORT]&gt;)</label><input class="input mono" id="nd-conn-addr" placeholder="z6MkrLMM…@iris.radicle.network:8776" /></div>
          <div class="form-group"><label class="form-label">Timeout (optional)</label><input class="input" id="nd-conn-to" placeholder="10s" /></div>
          <div class="form-group" style="flex:0"><button class="btn btn-primary" id="nd-conn-go">Connect</button></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Node Inventory (<code>rad node inventory</code>)</h3>
          <div class="input-group" style="width:360px">
            <input class="input mono" id="nd-inv-nid" placeholder="Inspect another NID (blank = self)" />
            <button class="btn btn-sm" id="nd-inv-go">Query</button>
          </div>
        </div>
        <pre class="code-block" id="nd-inv-out">${RG.esc((inv.rids || []).join("\n") || inv.raw || "(empty inventory)")}</pre>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Active Node Config &amp; External Addresses (<code>rad node config</code>)</h3></div>
        <div class="form-label">External Addresses (<code>--addresses</code>)</div>
        <pre class="code-block" style="margin-bottom:10px">${RG.esc(addrs.raw || "(none)")}</pre>
        <div class="form-label">Live Node Config</div>
        <pre class="code-block">${RG.esc(ncfg.raw || ncfg.stderr || "")}</pre>
      </div>
    `;

    const stopBtn = body.querySelector("#nd-stop");
    if (stopBtn) {
      stopBtn.onclick = async () => {
        const r = await RG.apiPost("/api/rad/node/stop");
        RG.handleCmdResult(r, "Stopped Radicle node");
        RG.app.refreshAll();
      };
    }
    const startBtn = body.querySelector("#nd-start");
    if (startBtn) {
      startBtn.onclick = async () => {
        const r = await RG.apiPost("/api/rad/node/start", {});
        RG.handleCmdResult(r, "Started Radicle node");
        RG.app.refreshAll();
      };
    }
    body.querySelector("#nd-start-adv").onclick = () => {
      RG.openModal({
        title: "Start Node with Custom Options (rad node start -- ...)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Listen Address (--listen)</label><input class="input mono" id="ns-listen" placeholder="0.0.0.0:8776" /></div>
          <div class="form-group"><label class="form-label">Log Level (--log-level)</label><select class="select" id="ns-lvl"><option value="">default (info)</option><option value="debug">debug</option><option value="trace">trace</option><option value="warn">warn</option><option value="error">error</option></select></div>
          <div class="form-group"><label class="form-label">Binary Path (--path)</label><input class="input mono" id="ns-path" placeholder="radicle-node" /></div>
          <label class="checkbox-row"><input type="checkbox" id="ns-force" /> Force start even if control socket exists (--force)</label>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Start Node",
            cls: "btn-primary",
            onClick: async (m) => {
              const r = await RG.apiPost("/api/rad/node/start", {
                listen: m.querySelector("#ns-listen").value.trim() || null,
                log_level: m.querySelector("#ns-lvl").value || null,
                binary_path: m.querySelector("#ns-path").value.trim() || null,
                force: m.querySelector("#ns-force").checked,
              });
              RG.handleCmdResult(r, "Started node");
              RG.app.refreshAll();
            },
          },
        ],
      });
    };
    body.querySelector("#nd-ann-inv").onclick = async () => {
      const r = await RG.apiPost("/api/rad/sync", { inventory: true });
      RG.handleCmdResult(r, "Announced node inventory to network");
    };
    body.querySelector("#nd-conn-go").onclick = async () => {
      const addr = body.querySelector("#nd-conn-addr").value.trim();
      if (!addr) return RG.toast("Peer address required", "err");
      const r = await RG.apiPost("/api/rad/node/connect", { addr, timeout: body.querySelector("#nd-conn-to").value.trim() || null });
      if (RG.handleCmdResult(r, "Connected to peer")) renderNode(body);
    };
    body.querySelector("#nd-inv-go").onclick = async () => {
      const nid = body.querySelector("#nd-inv-nid").value.trim();
      const r = await RG.apiGet("/api/rad/node/inventory", { nid });
      body.querySelector("#nd-inv-out").textContent = (r.rids || []).join("\n") || r.raw || r.stderr || "(empty)";
    };
  }

  async function renderPolicies(body) {
    const pol = await RG.apiGet("/api/rad/policies");
    const seeding = pol.seeding || [];
    const following = pol.following || [];

    body.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Repository Seeding Policies (<code>rad seed</code> / <code>rad unseed</code> / <code>rad block</code>)</h3></div>
        <div class="form-row" style="margin-bottom:10px">
          <div class="form-group" style="flex:2"><label class="form-label">Repository ID (RID)</label><input class="input mono" id="pol-rid" value="${RG.esc(RG.currentRid() || "")}" placeholder="rad:z3gqcJUoA1n9HaHKufZs5FCSGgv5" /></div>
          <div class="form-group"><label class="form-label">Scope</label><select class="select" id="pol-scope"><option value="all">all</option><option value="followed">followed</option></select></div>
          <div class="form-group"><label class="form-label">From Seed NID (optional)</label><input class="input mono" id="pol-from" placeholder="z6Mk…" /></div>
          <div class="form-group"><label class="form-label">Timeout</label><input class="input" id="pol-to" placeholder="9s" /></div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px">
          <label class="checkbox-row"><input type="checkbox" id="pol-nofetch" /> --no-fetch</label>
          <button class="btn btn-primary btn-sm" id="btn-seed-go">Seed Repository</button>
          <button class="btn btn-danger btn-sm" id="btn-block-rid">Block RID (rad block)</button>
          <button class="btn btn-sm" id="btn-unblock-rid">Unblock RID (rad unblock)</button>
        </div>
        <table class="data-table">
          <thead><tr><th>RID</th><th>Policy</th><th>Scope</th><th>Actions</th></tr></thead>
          <tbody>
            ${seeding.map((s) => `<tr>
              <td class="mono">${RG.esc(s.rid)}</td>
              <td><span class="badge ${s.policy === "allow" ? "badge-open" : "badge-danger"}">${RG.esc(s.policy)}</span></td>
              <td><span class="badge ${s.scope === "all" ? "badge-rad" : "badge-muted"}">${RG.esc(s.scope)}</span></td>
              <td style="white-space:nowrap">
                <button class="btn btn-xs" data-ps="clone" data-id="${RG.esc(s.rid)}">Clone</button>
                <button class="btn btn-xs" data-ps="${s.scope === "all" ? "scope-followed" : "scope-all"}" data-id="${RG.esc(s.rid)}" title="Switch seeding scope to ${s.scope === "all" ? "followed (delegates & followed peers only)" : "all (all peers & fetch)"}">Switch Scope</button>
                <button class="btn btn-xs" data-ps="${s.policy === "block" ? "unblock" : "block"}" data-id="${RG.esc(s.rid)}">${s.policy === "block" ? "Unblock" : "Block"}</button>
                <button class="btn btn-xs btn-danger" data-ps="unseed" data-id="${RG.esc(s.rid)}">Unseed</button>
              </td>
            </tr>`).join("") || `<tr><td colspan="4" class="muted">No repository seeding policies.</td></tr>`}
          </tbody>
        </table>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Node Follow Policies (<code>rad follow</code> / <code>rad unfollow</code> / <code>rad block</code>)</h3></div>
        <div class="form-row" style="margin-bottom:10px">
          <div class="form-group" style="flex:2"><label class="form-label">Peer NID or DID</label><input class="input mono" id="pol-nid" placeholder="z6Mk… or did:key:z6Mk…" /></div>
          <div class="form-group"><label class="form-label">Alias (optional)</label><input class="input" id="pol-alias" placeholder="alice" /></div>
          <div class="form-group" style="flex:0;display:flex;gap:6px">
            <button class="btn btn-primary" id="btn-follow-go">Follow</button>
            <button class="btn btn-danger" id="btn-block-nid">Block</button>
          </div>
        </div>
        <table class="data-table">
          <thead><tr><th>NID</th><th>Alias</th><th>Policy</th><th>Actions</th></tr></thead>
          <tbody>
            ${following.map((f) => `<tr>
              <td class="mono">${RG.esc(f.nid)}</td>
              <td><strong>${RG.esc(f.alias || "—")}</strong></td>
              <td><span class="badge ${f.policy === "allow" ? "badge-open" : "badge-danger"}">${RG.esc(f.policy)}</span></td>
              <td style="white-space:nowrap">
                <button class="btn btn-xs" data-pf="${f.policy === "block" ? "unblock" : "block"}" data-id="${RG.esc(f.nid)}">${f.policy === "block" ? "Unblock" : "Block"}</button>
                <button class="btn btn-xs btn-danger" data-pf="unfollow" data-id="${RG.esc(f.nid)}">Unfollow</button>
              </td>
            </tr>`).join("") || `<tr><td colspan="4" class="muted">No followed or blocked nodes yet.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;

    body.querySelector("#btn-seed-go").onclick = async () => {
      const rid = body.querySelector("#pol-rid").value.trim();
      if (!rid) return RG.toast("RID is required", "err");
      const from = body.querySelector("#pol-from").value.trim();
      const r = await RG.apiPost("/api/rad/seed", {
        rids: [rid],
        scope: body.querySelector("#pol-scope").value,
        from_nodes: from ? [from] : [],
        timeout: body.querySelector("#pol-to").value.trim() || null,
        no_fetch: body.querySelector("#pol-nofetch").checked,
      });
      if (RG.handleCmdResult(r, `Seeded ${rid}`)) renderPolicies(body);
    };
    body.querySelector("#btn-block-rid").onclick = async () => {
      const t = body.querySelector("#pol-rid").value.trim();
      if (!t) return;
      const r = await RG.apiPost("/api/rad/block", { target: t });
      if (RG.handleCmdResult(r, `Blocked ${t}`)) renderPolicies(body);
    };
    body.querySelector("#btn-unblock-rid").onclick = async () => {
      const t = body.querySelector("#pol-rid").value.trim();
      if (!t) return;
      const r = await RG.apiPost("/api/rad/unblock", { target: t });
      if (RG.handleCmdResult(r, `Unblocked ${t}`)) renderPolicies(body);
    };
    body.querySelector("#btn-follow-go").onclick = async () => {
      const nid = body.querySelector("#pol-nid").value.trim();
      if (!nid) return RG.toast("NID/DID required", "err");
      const r = await RG.apiPost("/api/rad/follow", { nid, alias: body.querySelector("#pol-alias").value.trim() || null });
      if (RG.handleCmdResult(r, `Followed ${nid}`)) renderPolicies(body);
    };
    body.querySelector("#btn-block-nid").onclick = async () => {
      const nid = body.querySelector("#pol-nid").value.trim();
      if (!nid) return;
      const r = await RG.apiPost("/api/rad/block", { target: nid });
      if (RG.handleCmdResult(r, `Blocked ${nid}`)) renderPolicies(body);
    };

    body.querySelectorAll("[data-ps]").forEach((b) => {
      b.onclick = async () => {
        const act = b.dataset.ps;
        const id = b.dataset.id;
        if (act === "clone") return RG.app.modalRadClone(id);
        if (act === "scope-all" || act === "scope-followed") {
          const nextScope = act === "scope-all" ? "all" : "followed";
          const nodeRunning = Boolean(RG.state.bootstrap && RG.state.bootstrap.node_status && RG.state.bootstrap.node_status.running);
          const r = await RG.apiPost("/api/rad/seed", {
            rids: [id],
            scope: nextScope,
            no_fetch: nextScope === "followed" || !nodeRunning,
          });
          if (RG.handleCmdResult(r, `Updated ${id} scope to '${nextScope}'`)) renderPolicies(body);
          return;
        }
        const ep = act === "unseed" ? "/api/rad/unseed" : act === "block" ? "/api/rad/block" : "/api/rad/unblock";
        const r = await RG.apiPost(ep, act === "unseed" ? { rids: [id] } : { target: id });
        if (RG.handleCmdResult(r, `${act} succeeded`)) renderPolicies(body);
      };
    });
    body.querySelectorAll("[data-pf]").forEach((b) => {
      b.onclick = async () => {
        const act = b.dataset.pf;
        const id = b.dataset.id;
        const ep = act === "unfollow" ? "/api/rad/unfollow" : act === "block" ? "/api/rad/block" : "/api/rad/unblock";
        const r = await RG.apiPost(ep, act === "unfollow" ? { nid: id } : { target: id });
        if (RG.handleCmdResult(r, `${act} succeeded`)) renderPolicies(body);
      };
    });
  }

  async function renderRouting(body, search = "", ridFilter = "", nidFilter = "") {
    const res = await RG.apiGet("/api/rad/node/routing", { search, rid: ridFilter, nid: nidFilter, limit: 300 });
    const entries = res.entries || [];

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Network Routing Table (<code>rad node routing --json</code>)</h3>
          <span class="muted">Showing ${entries.length} of ${res.total || 0} route(s)</span>
        </div>
        <div class="form-row" style="margin-bottom:10px">
          <input class="input mono" id="rt-search" placeholder="Search RID or NID…" value="${RG.esc(search)}" />
          <input class="input mono" id="rt-rid" placeholder="Filter exact --rid" value="${RG.esc(ridFilter)}" />
          <input class="input mono" id="rt-nid" placeholder="Filter exact --nid" value="${RG.esc(nidFilter)}" />
          <button class="btn btn-primary" id="rt-go" style="flex:0">Filter</button>
        </div>
        <div style="max-height:60vh;overflow:auto">
          <table class="data-table">
            <thead><tr><th>Repository ID (RID)</th><th>Seed Node ID (NID)</th><th>Quick Actions</th></tr></thead>
            <tbody>
              ${entries.map((e) => `<tr>
                <td class="mono">${RG.esc(e.rid)}</td>
                <td class="mono">${RG.esc(e.nid)}</td>
                <td style="white-space:nowrap">
                  <button class="btn btn-xs" data-rt="seed" data-rid="${RG.esc(e.rid)}" data-nid="${RG.esc(e.nid)}">Seed</button>
                  <button class="btn btn-xs btn-primary" data-rt="clone" data-rid="${RG.esc(e.rid)}" data-nid="${RG.esc(e.nid)}">Clone</button>
                  <button class="btn btn-xs" data-rt="follow" data-nid="${RG.esc(e.nid)}">Follow Node</button>
                </td>
              </tr>`).join("") || `<tr><td colspan="3" class="muted">No routing entries match.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    const doFilter = () => renderRouting(
      body,
      body.querySelector("#rt-search").value.trim(),
      body.querySelector("#rt-rid").value.trim(),
      body.querySelector("#rt-nid").value.trim()
    );
    body.querySelector("#rt-go").onclick = doFilter;
    body.querySelectorAll("input").forEach((inp) => inp.onkeydown = (e) => { if (e.key === "Enter") doFilter(); });

    body.querySelectorAll("[data-rt]").forEach((b) => {
      b.onclick = async () => {
        if (b.dataset.rt === "clone") return RG.app.modalRadClone(b.dataset.rid, b.dataset.nid);
        if (b.dataset.rt === "seed") {
          const r = await RG.apiPost("/api/rad/seed", { rids: [b.dataset.rid], from_nodes: [b.dataset.nid] });
          RG.handleCmdResult(r, `Seeded ${b.dataset.rid}`);
        } else if (b.dataset.rt === "follow") {
          const r = await RG.apiPost("/api/rad/follow", { nid: b.dataset.nid });
          RG.handleCmdResult(r, `Followed ${b.dataset.nid}`);
        }
      };
    });
  }

  function renderEvents(body) {
    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Live Node Event Stream (<code>rad node events</code>)</h3>
          <div style="display:flex;gap:6px">
            <button class="btn btn-sm" id="ev-pause">${eventsPaused ? "Resume" : "Pause"}</button>
            <button class="btn btn-sm" id="ev-clear">Clear</button>
          </div>
        </div>
        <pre class="code-block" id="ev-log" style="max-height:66vh">${RG.esc(eventLines.join("\n") || "Listening for live Radicle node events…")}</pre>
      </div>`;

    const logEl = body.querySelector("#ev-log");
    body.querySelector("#ev-pause").onclick = (e) => {
      eventsPaused = !eventsPaused;
      e.target.textContent = eventsPaused ? "Resume" : "Pause";
    };
    body.querySelector("#ev-clear").onclick = () => {
      eventLines = [];
      logEl.textContent = "";
    };

    eventSource = new EventSource("/api/stream/node-events");
    eventSource.onmessage = (ev) => {
      if (eventsPaused) return;
      try {
        const msg = JSON.parse(ev.data);
        const ts = new Date().toLocaleTimeString();
        eventLines.unshift(`[${ts}] ${msg.raw || JSON.stringify(msg)}`);
        if (eventLines.length > 300) eventLines.pop();
        logEl.textContent = eventLines.join("\n");
      } catch {}
    };
  }

  async function renderLogsDebugStats(body, lines = 150) {
    const [statsRes, logsRes, dbgRes] = await Promise.all([
      RG.apiGet("/api/rad/stats"),
      RG.apiGet("/api/rad/node/logs", { lines }),
      RG.apiGet("/api/rad/node/debug"),
    ]);

    const s = statsRes.data || {};
    const loc = s.local || {};
    const reps = s.repos || {};
    const nds = s.nodes || {};

    body.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Network &amp; Local Metrics (<code>rad stats</code>)</h3></div>
        <div class="stats-grid" style="margin-bottom:0">
          <div class="stat-card"><div class="stat-label">Local Repos</div><div class="stat-value">${loc.repos ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Local Patches</div><div class="stat-value">${loc.patches ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Local Issues</div><div class="stat-value">${loc.issues ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Local Pushes</div><div class="stat-value">${loc.pushes ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Network Repos</div><div class="stat-value">${reps.unique ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Network Replicas</div><div class="stat-value">${reps.replicas ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Known Nodes</div><div class="stat-value">${nds.all ?? "—"}</div></div>
          <div class="stat-card"><div class="stat-label">Online (Daily)</div><div class="stat-value">${nds.onlineDaily ?? "—"}</div></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Node Logs (<code>rad node logs --lines ${lines}</code>)</h3>
          <div style="display:flex;gap:6px;align-items:center">
            <input class="input" type="number" id="lg-lines" value="${lines}" style="width:90px" />
            <button class="btn btn-sm" id="lg-reload">Reload</button>
          </div>
        </div>
        <pre class="code-block">${RG.esc(logsRes.logs || logsRes.stderr || "(no logs)")}</pre>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Live Node Debug Telemetry (<code>rad node debug</code>)</h3></div>
        <pre class="code-block">${RG.esc(dbgRes.data ? JSON.stringify(dbgRes.data, null, 2) : (dbgRes.raw || dbgRes.stderr || ""))}</pre>
      </div>
    `;

    body.querySelector("#lg-reload").onclick = () => {
      const n = parseInt(body.querySelector("#lg-lines").value || "150", 10);
      renderLogsDebugStats(body, n);
    };
  }

  async function renderDb(body, dbName = "node.db") {
    const tbls = await RG.apiGet("/api/rad/node/db/tables", { db: dbName });
    const tableNames = (tbls.rows || []).map((r) => r[0]);

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Read-Only SQLite Inspector</h3>
          <select class="select" id="db-select" style="width:auto">
            <option value="node.db" ${dbName === "node.db" ? "selected" : ""}>node.db</option>
            <option value="policies.db" ${dbName === "policies.db" ? "selected" : ""}>policies.db</option>
            <option value="notifications.db" ${dbName === "notifications.db" ? "selected" : ""}>notifications.db</option>
          </select>
        </div>
        <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:10px">
          ${tableNames.map((t) => `<button class="btn btn-xs" data-tbl="${RG.esc(t)}">${RG.esc(t)}</button>`).join("")}
        </div>
        <div class="form-group">
          <textarea class="textarea textarea-mono" id="db-ro-sql" style="min-height:60px">SELECT * FROM "${RG.esc(tableNames[0] || "nodes")}" LIMIT 50;</textarea>
        </div>
        <button class="btn btn-primary btn-sm" id="db-ro-run">Run Read-Only SELECT</button>
        <div id="db-ro-out" style="margin-top:12px;overflow:auto;max-height:320px"></div>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Write SQL via <code>rad node db exec</code> (Advanced)</h3></div>
        <p class="muted" style="margin-top:0">Executes SQL directly on the local Radicle node database using <code>rad node db exec &lt;SQL&gt;</code>. Use with care.</p>
        <div class="form-group"><textarea class="textarea textarea-mono" id="db-rw-sql" placeholder="e.g. DELETE FROM ..."></textarea></div>
        <button class="btn btn-danger btn-sm" id="db-rw-run">Execute rad node db exec</button>
      </div>
    `;

    body.querySelector("#db-select").onchange = (e) => renderDb(body, e.target.value);
    body.querySelectorAll("[data-tbl]").forEach((b) => {
      b.onclick = () => {
        body.querySelector("#db-ro-sql").value = `SELECT * FROM "${b.dataset.tbl}" LIMIT 50;`;
        body.querySelector("#db-ro-run").click();
      };
    });
    body.querySelector("#db-ro-run").onclick = async () => {
      const r = await RG.apiPost("/api/rad/node/db/query", { db: dbName, sql: body.querySelector("#db-ro-sql").value });
      const out = body.querySelector("#db-ro-out");
      if (!r.ok) {
        out.innerHTML = `<pre class="code-block" style="color:var(--danger)">${RG.esc(r.error)}</pre>`;
        return;
      }
      out.innerHTML = `<table class="data-table">
        <thead><tr>${(r.columns || []).map((c) => `<th>${RG.esc(c)}</th>`).join("")}</tr></thead>
        <tbody>${(r.rows || []).map((row) => `<tr>${row.map((v) => `<td class="mono">${RG.esc(v === null ? "NULL" : String(v).slice(0, 120))}</td>`).join("")}</tr>`).join("")}</tbody>
      </table>`;
    };
    body.querySelector("#db-rw-run").onclick = () => {
      const sql = body.querySelector("#db-rw-sql").value.trim();
      if (!sql) return RG.toast("Enter an SQL statement", "err");
      RG.openModal({
        title: "Confirm rad node db exec",
        bodyHtml: `<p>Execute this SQL statement on your node database?</p><pre class="code-block">${RG.esc(sql)}</pre>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Execute",
            cls: "btn-danger",
            onClick: async () => {
              const r = await RG.apiPost("/api/rad/node/db/exec", { sql });
              RG.handleCmdResult(r, "Executed node DB SQL");
            },
          },
        ],
      });
    };
  }

  async function renderInbox(body, allRepos = true, sortBy = "timestamp", reverse = false) {
    const rid = RG.currentRid();
    const res = await RG.apiGet("/api/rad/inbox", {
      rid,
      all: allRepos ? "1" : "0",
      sort_by: sortBy,
      reverse: reverse ? "1" : "0",
    });
    const items = res.items || [];

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Radicle Inbox (<code>rad inbox</code>) — ${res.unread_count || 0} unread</h3>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
            <label class="checkbox-row"><input type="checkbox" id="ib-all" ${allRepos ? "checked" : ""} /> All repos (--all)</label>
            <select class="select" id="ib-sort" style="width:auto;padding:2px 8px">
              <option value="timestamp" ${sortBy === "timestamp" ? "selected" : ""}>Sort: Timestamp</option>
              <option value="id" ${sortBy === "id" ? "selected" : ""}>Sort: ID</option>
            </select>
            <label class="checkbox-row"><input type="checkbox" id="ib-rev" ${reverse ? "checked" : ""} /> Reverse</label>
            <button class="btn btn-sm btn-danger" id="ib-clear-all">Clear All (rad inbox clear)</button>
          </div>
        </div>
        <table class="data-table">
          <thead><tr><th>ID</th><th>Status</th><th>Repository</th><th>Ref</th><th>Updated</th><th>Actions</th></tr></thead>
          <tbody>
            ${items.map((it) => `<tr>
              <td class="mono">${RG.esc(it.id)}</td>
              <td>${it.read ? `<span class="badge badge-muted">read</span>` : `<span class="badge badge-accent">● unread</span>`}</td>
              <td class="mono">${RG.esc(it.repo)}</td>
              <td class="mono">${RG.esc(it.ref)}</td>
              <td class="muted">${RG.fmtTime(it.timestamp)}</td>
              <td style="white-space:nowrap">
                <button class="btn btn-xs btn-primary" data-iba="show" data-id="${RG.esc(it.id)}">Show</button>
                <button class="btn btn-xs btn-danger" data-iba="clear" data-id="${RG.esc(it.id)}">Clear</button>
              </td>
            </tr>`).join("") || `<tr><td colspan="6" class="muted">Inbox is empty 🎉</td></tr>`}
          </tbody>
        </table>
        ${res.raw ? `<details style="margin-top:12px"><summary class="muted">Raw CLI output</summary><pre class="code-block" style="margin-top:6px">${RG.esc(res.raw)}</pre></details>` : ""}
      </div>
    `;

    const reload = () => renderInbox(
      body,
      body.querySelector("#ib-all").checked,
      body.querySelector("#ib-sort").value,
      body.querySelector("#ib-rev").checked
    );
    body.querySelector("#ib-all").onchange = reload;
    body.querySelector("#ib-sort").onchange = reload;
    body.querySelector("#ib-rev").onchange = reload;

    body.querySelector("#ib-clear-all").onclick = () => {
      RG.openModal({
        title: "Clear Notifications?",
        bodyHtml: `<p>Clear ${allRepos ? "ALL" : "current repository"} notifications? Cleared notifications cannot be restored.</p>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Clear",
            cls: "btn-danger",
            onClick: async () => {
              const r = await RG.apiPost("/api/rad/inbox/clear", { all: allRepos, rid });
              if (RG.handleCmdResult(r, "Cleared inbox")) {
                await RG.app.refreshHeaderOnly();
                reload();
              }
            },
          },
        ],
      });
    };

    body.querySelectorAll("[data-iba]").forEach((b) => {
      b.onclick = async () => {
        const id = b.dataset.id;
        if (b.dataset.iba === "show") {
          const r = await RG.apiPost("/api/rad/inbox/show", { id });
          RG.openModal({
            title: `Notification #${id} (marked read)`,
            width: "680px",
            bodyHtml: `<pre class="code-block">${RG.esc(r.stdout || r.stderr)}</pre>`,
            buttons: [{ label: "Close" }],
          });
          await RG.app.refreshHeaderOnly();
          reload();
        } else {
          const r = await RG.apiPost("/api/rad/inbox/clear", { ids: [id] });
          if (RG.handleCmdResult(r, `Cleared notification #${id}`)) {
            await RG.app.refreshHeaderOnly();
            reload();
          }
        }
      };
    });
  }

  return { render, setSubtab, closeEventsStream };
})();
