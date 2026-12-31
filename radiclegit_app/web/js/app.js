/* Main RadicleGIT Controller: GitHub Desktop Toolbar, Popovers, Modals, Activity SSE & Router */

window.RG = window.RG || {};

RG.app = (function () {
  let activitySource = null;

  async function init() {
    wireStaticControls();
    connectActivityStream();
    await loadActivityHistory();
    await refreshAll();
  }

  function wireStaticControls() {
    // Modal close
    document.getElementById("modal-close").onclick = RG.closeModal;
    document.getElementById("modal-backdrop").onclick = (e) => {
      if (e.target.id === "modal-backdrop") RG.closeModal();
    };

    // Close popovers on outside click
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".tb-dropdown-wrap")) closePopovers();
    });

    // Escape closes modal/popovers
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        RG.closeModal();
        closePopovers();
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "r") {
        e.preventDefault();
        refreshAll();
      }
    });

    // Topbar dropdown triggers
    document.getElementById("btn-repo-picker").onclick = (e) => {
      e.stopPropagation();
      togglePopover("repo-popover", buildRepoPopover);
    };
    document.getElementById("btn-branch-picker").onclick = (e) => {
      e.stopPropagation();
      togglePopover("branch-popover", buildBranchPopover);
    };
    document.getElementById("btn-sync-menu").onclick = (e) => {
      e.stopPropagation();
      togglePopover("sync-popover", buildSyncPopover);
    };
    document.getElementById("btn-sync-primary").onclick = runPrimarySync;

    // Right toolbar buttons
    document.getElementById("btn-open-external").onclick = openExternalMenu;
    document.getElementById("btn-auth-pill").onclick = () => RG.openAuthModal();
    document.getElementById("btn-node-pill").onclick = () => {
      RG.views.network.setSubtab("node");
      switchTab("network");
    };
    document.getElementById("btn-inbox-pill").onclick = () => {
      RG.views.network.setSubtab("inbox");
      switchTab("network");
    };
    document.getElementById("btn-refresh-all").onclick = refreshAll;
    document.getElementById("btn-theme-toggle").onclick = toggleTheme;
    document.getElementById("btn-cli-drawer").onclick = () => {
      document.getElementById("cli-drawer").classList.toggle("hidden");
    };
    document.getElementById("btn-cli-close").onclick = () => {
      document.getElementById("cli-drawer").classList.add("hidden");
    };
    document.getElementById("btn-cli-clear").onclick = async () => {
      await RG.apiPost("/api/activity/clear");
      RG.state.cliEntries = [];
      renderCliDrawer();
    };

    // Nav rail
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });
  }

  function closePopovers() {
    document.querySelectorAll(".popover").forEach((p) => p.classList.add("hidden"));
  }

  async function togglePopover(id, builderFn) {
    const el = document.getElementById(id);
    const wasHidden = el.classList.contains("hidden");
    closePopovers();
    if (wasHidden) {
      el.classList.remove("hidden");
      el.innerHTML = `<div class="loading-state" style="padding:14px">Loading…</div>`;
      await builderFn(el);
    }
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    RG.apiPost("/api/preferences", { theme: next });
  }

  // ── Bootstrap & Topbar Updates ─────────────────────────────────────────

  async function refreshHeaderOnly() {
    const boot = await RG.apiGet("/api/bootstrap");
    RG.state.bootstrap = boot;
    RG.state.activeRepo = boot.active_repo;
    RG.state.hasNativePicker = Boolean(boot.has_native_picker);
    if (boot.active_repo && boot.active_repo.rad_rid) {
      RG.state.activeRid = boot.active_repo.rad_rid;
    } else if (boot.active_repo) {
      RG.state.activeRid = null;
    }
    if (boot.state) {
      document.documentElement.setAttribute("data-theme", boot.state.theme || "dark");
      RG.state.diffMode = boot.state.diff_mode || "unified";
      RG.state.announceDefault = boot.state.announce_default !== false;
    }

    // Repo segment
    const repoNameEl = document.getElementById("tb-repo-name");
    const radBadge = document.getElementById("tb-repo-rad-badge");
    if (boot.active_repo) {
      repoNameEl.textContent = boot.active_repo.name;
      radBadge.classList.toggle("hidden", !boot.active_repo.has_rad);
      radBadge.textContent = boot.active_repo.has_rad ? "RAD" : "";
      document.title = `RadicleGIT — ${boot.active_repo.name} (${boot.active_repo.branch || "HEAD"})`;
    } else if (RG.state.activeRid) {
      repoNameEl.textContent = RG.shortId(RG.state.activeRid, 18);
      radBadge.classList.remove("hidden");
      radBadge.textContent = "STORAGE";
      document.title = `RadicleGIT — ${RG.shortId(RG.state.activeRid, 18)}`;
    } else {
      repoNameEl.textContent = "No repository selected";
      radBadge.classList.add("hidden");
      document.title = "RadicleGIT";
    }

    // Branch segment
    const brEl = document.getElementById("tb-branch-name");
    const opBadge = document.getElementById("tb-op-badge");
    if (boot.active_repo) {
      brEl.textContent = boot.active_repo.branch || "—";
      opBadge.textContent = boot.active_repo.operation ? boot.active_repo.operation.toUpperCase() : "";
      opBadge.classList.toggle("hidden", !boot.active_repo.operation);
    } else {
      brEl.textContent = "—";
      opBadge.classList.add("hidden");
    }

    // Primary Sync button smart label
    const syncLabel = document.getElementById("tb-sync-label");
    const syncTitle = document.getElementById("tb-sync-title");
    const abEl = document.getElementById("tb-ab-counts");
    if (boot.active_repo) {
      const { ahead, behind, has_rad } = boot.active_repo;
      if (ahead > 0 && behind === 0) {
        syncLabel.textContent = has_rad ? "Push & Announce" : "Push Origin";
        syncTitle.textContent = "Push Commits";
      } else if (behind > 0) {
        syncLabel.textContent = "Pull Changes";
        syncTitle.textContent = "Pull";
      } else {
        syncLabel.textContent = has_rad ? "Git + Radicle" : "Git Remote";
        syncTitle.textContent = has_rad ? "Fetch & Sync" : "Fetch All";
      }
      if (ahead > 0 || behind > 0) {
        abEl.textContent = `${ahead ? `↑${ahead}` : ""}${ahead && behind ? " " : ""}${behind ? `↓${behind}` : ""}`;
        abEl.classList.remove("hidden");
      } else {
        abEl.classList.add("hidden");
      }
    } else {
      syncLabel.textContent = "Radicle";
      syncTitle.textContent = "Sync Network";
      abEl.classList.add("hidden");
    }

    // Radicle ssh-agent key lock indicator (hidden when unlocked)
    const auth = boot.rad_auth || {};
    const authPill = document.getElementById("btn-auth-pill");
    const authIcon = document.getElementById("auth-pill-icon");
    const authText = document.getElementById("auth-pill-text");
    if (authPill) {
      if (auth.has_profile && auth.key_ready) {
        authPill.classList.add("hidden");
      } else {
        authPill.classList.remove("hidden");
        if (!auth.has_profile) {
          authIcon.textContent = "🔑";
          authText.textContent = "Init Radicle";
          authPill.title = "No Radicle profile configured — click to initialize with rad auth";
        } else if (auth.agent_available === false) {
          authIcon.textContent = "⚠";
          authText.textContent = "SSH Agent Offline";
          authPill.title = auth.error || "ssh-agent is unavailable";
        } else {
          authIcon.textContent = "🔒";
          authText.textContent = "Key Locked — Unlock";
          authPill.title = `Radicle key${auth.alias ? ` (${auth.alias})` : ""} is not loaded in ssh-agent — click to unlock`;
        }
      }
    }

    // Node pill
    const ns = boot.node_status || {};
    const dot = document.getElementById("node-dot");
    dot.className = `status-dot ${ns.running ? "online" : "offline"}`;
    document.getElementById("node-pill-text").textContent = ns.running ? `Node · ${ns.peer_count || 0} peers` : "Node Offline";

    // Inbox badge
    const unread = boot.inbox_unread || 0;
    const ibBadge = document.getElementById("inbox-badge");
    ibBadge.textContent = String(unread);
    ibBadge.classList.toggle("hidden", unread === 0);
  }

  async function refreshAll() {
    await refreshHeaderOnly();
    await renderActiveTab();
  }

  function switchTab(tab) {
    if (RG.state.activeTab === "network" && tab !== "network") {
      RG.views.network.closeEventsStream();
    }
    RG.state.activeTab = tab;
    document.querySelectorAll(".nav-item").forEach((n) => {
      n.classList.toggle("active", n.dataset.tab === tab);
    });
    renderActiveTab();
  }

  async function renderActiveTab() {
    const ws = document.getElementById("workspace");
    // Give each tab render its own isolated slot so an earlier slow async render
    // can never overwrite the DOM after the user switches tabs.
    const slot = document.createElement("div");
    slot.style.cssText = "display:flex;flex-direction:column;flex:1;min-width:0;min-height:0;overflow:hidden;";
    ws.innerHTML = "";
    ws.appendChild(slot);

    const tab = RG.state.activeTab;
    if (tab === "changes") await RG.views.git.renderChanges(slot);
    else if (tab === "history") await RG.views.git.renderHistory(slot);
    else if (tab === "branches") await RG.views.git.renderBranches(slot);
    else if (tab === "patches") await RG.views.patches.render(slot);
    else if (tab === "issues") await RG.views.issues.render(slot);
    else if (tab === "identity") await RG.views.identity.render(slot);
    else if (tab === "network") await RG.views.network.render(slot);
    else if (tab === "settings") await RG.views.settings.render(slot);
  }

  // ── Topbar Popover 1: Repository Switcher ──────────────────────────────

  async function buildRepoPopover(el) {
    const [boot, radLs] = await Promise.all([
      Promise.resolve(RG.state.bootstrap),
      RG.apiGet("/api/rad/ls", { mode: "all" }),
    ]);
    const locals = (boot && boot.local_repos) || [];
    const storageRepos = radLs.repositories || [];
    const activePath = RG.repoPath();

    el.innerHTML = `
      <div class="popover-header">
        <input class="input" id="rp-filter" placeholder="Filter repositories…" />
      </div>
      <div class="popover-list" id="rp-list">
        <div class="popover-section-title">Local Working Copies (${locals.length})</div>
        ${locals.map((r) => `
          <div class="popover-item ${r.path === activePath ? "active" : ""}" data-sel-local="${RG.esc(r.path)}">
            <div style="flex:1;min-width:0">
              <div style="display:flex;align-items:center;gap:6px">
                <strong>${RG.esc(r.name)}</strong>
                ${r.has_rad ? `<span class="badge badge-rad">RAD</span>` : `<span class="badge badge-muted">Git</span>`}
                <span class="muted mono" style="font-size:11px">${RG.esc(r.branch)}</span>
              </div>
              <span class="popover-item-sub mono">${RG.esc(r.path)}</span>
            </div>
            <button class="btn btn-xs btn-ghost" data-rm-local="${RG.esc(r.path)}" title="Remove from list">✕</button>
          </div>
        `).join("") || `<div class="muted" style="padding:8px">No local repositories added yet.</div>`}

        <div class="popover-section-title">Radicle Local Storage (<code>rad ls --all</code> · ${storageRepos.length})</div>
        ${storageRepos.map((s) => `
          <div class="popover-item" data-rad-storage="${RG.esc(s.rid)}">
            <div style="flex:1;min-width:0">
              <div style="display:flex;align-items:center;gap:6px">
                <strong>${RG.esc(s.name)}</strong>
                <span class="badge ${s.visibility === "private" ? "badge-warn" : "badge-open"}">${RG.esc(s.visibility)}</span>
              </div>
              <span class="popover-item-sub mono">${RG.esc(s.rid)}</span>
            </div>
            <button class="btn btn-xs btn-primary" data-rad-co="${RG.esc(s.rid)}" title="rad checkout">Checkout</button>
          </div>
        `).join("") || `<div class="muted" style="padding:8px">No repositories in Radicle storage.</div>`}
      </div>
      <div class="popover-footer">
        <button class="btn btn-xs btn-primary" id="rp-add-local">+ Add Local</button>
        <button class="btn btn-xs" id="rp-create">New Repo</button>
        <button class="btn btn-xs" id="rp-rad-clone">rad clone</button>
        <button class="btn btn-xs" id="rp-git-clone">git clone</button>
        ${activePath && !RG.currentRid() ? `<button class="btn btn-xs btn-success" id="rp-rad-init">rad init current</button>` : ""}
      </div>
    `;

    el.querySelector("#rp-filter").oninput = (e) => {
      const q = e.target.value.toLowerCase();
      el.querySelectorAll(".popover-item").forEach((it) => {
        it.style.display = it.textContent.toLowerCase().includes(q) ? "" : "none";
      });
    };

    el.querySelectorAll("[data-sel-local]").forEach((row) => {
      row.onclick = async () => {
        await RG.apiPost("/api/workspace/select", { path: row.dataset.selLocal });
        closePopovers();
        await refreshAll();
      };
    });
    el.querySelectorAll("[data-rm-local]").forEach((b) => {
      b.onclick = async (e) => {
        e.stopPropagation();
        await RG.apiPost("/api/workspace/remove", { path: b.dataset.rmLocal });
        closePopovers();
        await refreshAll();
      };
    });
    el.querySelectorAll("[data-rad-storage]").forEach((row) => {
      row.onclick = async () => {
        // Inspect storage-only repo directly in Radicle views
        RG.state.activeRid = row.dataset.radStorage;
        await RG.apiPost("/api/workspace/select", { path: null });
        closePopovers();
        if (["changes", "history", "branches"].includes(RG.state.activeTab)) {
          switchTab("patches");
        }
        await refreshAll();
      };
    });
    el.querySelectorAll("[data-rad-co]").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        closePopovers();
        modalRadCheckout(b.dataset.radCo);
      };
    });

    el.querySelector("#rp-add-local").onclick = () => { closePopovers(); modalAddLocal(); };
    el.querySelector("#rp-create").onclick = () => { closePopovers(); modalCreateRepo(); };
    el.querySelector("#rp-rad-clone").onclick = () => { closePopovers(); modalRadClone(); };
    el.querySelector("#rp-git-clone").onclick = () => { closePopovers(); modalGitClone(); };
    const initBtn = el.querySelector("#rp-rad-init");
    if (initBtn) initBtn.onclick = () => { closePopovers(); modalRadInit(); };
  }

  // ── Topbar Popover 2: Branch Switcher ──────────────────────────────────

  async function buildBranchPopover(el) {
    const repoPath = RG.repoPath();
    if (!repoPath) {
      el.innerHTML = `<div class="muted" style="padding:14px">Select a local working copy first.</div>`;
      return;
    }
    const br = await RG.apiGet("/api/git/branches", { path: repoPath });
    el.innerHTML = `
      <div class="popover-header">
        <input class="input" id="bp-filter" placeholder="Filter branches…" />
        <button class="btn btn-sm btn-primary" id="bp-new">+ New</button>
      </div>
      <div class="popover-list">
        <div class="popover-section-title">Local Branches</div>
        ${(br.local || []).map((b) => `
          <button class="popover-item ${b.current ? "active" : ""}" data-co="${RG.esc(b.name)}">
            <span>${b.current ? "✓" : "⎇"}</span>
            <div style="flex:1;min-width:0"><strong>${RG.esc(b.name)}</strong><span class="popover-item-sub">${RG.esc(b.date)} · ${RG.esc(b.subject.slice(0, 40))}</span></div>
          </button>
        `).join("")}
        <div class="popover-section-title">Remote &amp; Peer Branches</div>
        ${(br.remote || []).slice(0, 40).map((b) => `
          <button class="popover-item" data-co="${RG.esc(b.name)}">
            <span>☁</span>
            <div style="flex:1;min-width:0"><span class="mono">${RG.esc(b.name)}</span><span class="popover-item-sub">${RG.esc(b.date)}</span></div>
          </button>
        `).join("") || `<div class="muted" style="padding:8px">No remote branches.</div>`}
      </div>
      <div class="popover-footer">
        <button class="btn btn-xs" id="bp-manage">Manage Branches, Tags &amp; Remotes →</button>
      </div>
    `;
    el.querySelector("#bp-filter").oninput = (e) => {
      const q = e.target.value.toLowerCase();
      el.querySelectorAll(".popover-item").forEach((it) => {
        it.style.display = it.textContent.toLowerCase().includes(q) ? "" : "none";
      });
    };
    el.querySelector("#bp-new").onclick = () => { closePopovers(); modalCreateBranch(); };
    el.querySelector("#bp-manage").onclick = () => { closePopovers(); switchTab("branches"); };
    el.querySelectorAll("[data-co]").forEach((b) => {
      b.onclick = async () => {
        const r = await RG.apiPost("/api/git/checkout", { path: repoPath, ref: b.dataset.co });
        closePopovers();
        if (RG.handleCmdResult(r, `Switched to ${b.dataset.co}`)) await refreshAll();
      };
    });
  }

  // ── Topbar Popover 3: Git + Radicle Sync Menu ──────────────────────────

  async function runPrimarySync() {
    const repo = RG.state.activeRepo;
    if (!repo) {
      const r = await RG.apiPost("/api/rad/sync", { inventory: true });
      RG.handleCmdResult(r, "Announced node inventory");
      return;
    }
    if (repo.ahead > 0 && repo.behind === 0) {
      const r = await RG.apiPost("/api/git/push", { path: repo.path });
      RG.handleCmdResult(r, "Pushed commits");
      if (repo.has_rad) {
        const s = await RG.apiPost("/api/rad/sync", { path: repo.path, rid: repo.rad_rid, fetch: false, announce: true });
        RG.handleCmdResult(s, "Announced refs to Radicle network");
      }
    } else if (repo.behind > 0) {
      const r = await RG.apiPost("/api/git/pull", { path: repo.path });
      RG.handleCmdResult(r, "Pulled updates");
    } else {
      const f = await RG.apiPost("/api/git/fetch", { path: repo.path });
      RG.handleCmdResult(f, "Fetched Git remotes");
      if (repo.has_rad) {
        const s = await RG.apiPost("/api/rad/sync", { path: repo.path, rid: repo.rad_rid, fetch: true, announce: true });
        RG.handleCmdResult(s, "Synced with Radicle network");
      }
    }
    await refreshAll();
  }

  async function buildSyncPopover(el) {
    const repoPath = RG.repoPath();
    const rid = RG.currentRid();
    el.innerHTML = `
      <div class="popover-list">
        <div class="popover-section-title">Git Remote Operations</div>
        <button class="popover-item" data-sa="fetch" ${repoPath ? "" : "disabled"}>↓ Fetch All Remotes (git fetch --all --prune)</button>
        <button class="popover-item" data-sa="pull" ${repoPath ? "" : "disabled"}>↓ Pull Current Branch</button>
        <button class="popover-item" data-sa="pull-rebase" ${repoPath ? "" : "disabled"}>↓ Pull with Rebase (--rebase)</button>
        <button class="popover-item" data-sa="push" ${repoPath ? "" : "disabled"}>↑ Push Current Branch</button>
        <button class="popover-item" data-sa="push-u" ${repoPath ? "" : "disabled"}>↑ Push &amp; Set Upstream (-u)</button>
        <button class="popover-item" data-sa="push-fwl" ${repoPath ? "" : "disabled"}>↑ Force Push with Lease</button>
        <button class="popover-item" data-sa="push-tags" ${repoPath ? "" : "disabled"}>↑ Push All Tags (--tags)</button>
        <div class="popover-section-title">Radicle Network Sync (<code>rad sync</code>)</div>
        <button class="popover-item" data-sa="rad-sync" ${rid ? "" : "disabled"}>⇄ Radicle Sync (Fetch + Announce)</button>
        <button class="popover-item" data-sa="rad-fetch" ${rid ? "" : "disabled"}>↓ Radicle Fetch Only (--fetch)</button>
        <button class="popover-item" data-sa="rad-announce" ${rid ? "" : "disabled"}>↑ Radicle Announce Only (--announce)</button>
        <button class="popover-item" data-sa="rad-inv">◈ Announce Node Inventory (--inventory)</button>
        <button class="popover-item" data-sa="rad-adv" ${rid ? "" : "disabled"}>⚙ Advanced Sync Options…</button>
        <div class="popover-section-title">Radicle Patches</div>
        <button class="popover-item" data-sa="open-patch" ${repoPath && rid ? "" : "disabled"}>⇄ Open New Patch from HEAD (refs/patches)</button>
      </div>
    `;

    el.querySelectorAll("[data-sa]").forEach((b) => {
      b.onclick = async () => {
        const a = b.dataset.sa;
        closePopovers();
        if (a === "rad-adv") return modalAdvancedSync();
        if (a === "open-patch") return RG.views.patches.openCreatePatchModal();
        let r;
        if (a === "fetch") r = await RG.apiPost("/api/git/fetch", { path: repoPath });
        else if (a === "pull") r = await RG.apiPost("/api/git/pull", { path: repoPath });
        else if (a === "pull-rebase") r = await RG.apiPost("/api/git/pull", { path: repoPath, rebase: true });
        else if (a === "push") r = await RG.apiPost("/api/git/push", { path: repoPath });
        else if (a === "push-u") r = await RG.apiPost("/api/git/push", { path: repoPath, set_upstream: true, remote: rid ? "rad" : "origin", refspec: RG.state.activeRepo.branch });
        else if (a === "push-fwl") r = await RG.apiPost("/api/git/push", { path: repoPath, force_with_lease: true });
        else if (a === "push-tags") r = await RG.apiPost("/api/git/push", { path: repoPath, tags: true });
        else if (a === "rad-sync") r = await RG.apiPost("/api/rad/sync", { path: repoPath, rid, fetch: true, announce: true });
        else if (a === "rad-fetch") r = await RG.apiPost("/api/rad/sync", { path: repoPath, rid, fetch: true, announce: false });
        else if (a === "rad-announce") r = await RG.apiPost("/api/rad/sync", { path: repoPath, rid, fetch: false, announce: true });
        else if (a === "rad-inv") r = await RG.apiPost("/api/rad/sync", { inventory: true });
        if (r) RG.handleCmdResult(r, `Completed: ${a}`);
        await refreshAll();
      };
    });
  }

  function openExternalMenu() {
    const repoPath = RG.repoPath();
    const rid = RG.currentRid();
    if (!repoPath && !rid) return RG.toast("Select a repository first", "err");
    const repoTitle = (RG.state.activeRepo && RG.state.activeRepo.name) || RG.shortId(rid, 18);
    RG.openModal({
      title: `Open ${repoTitle}`,
      width: "440px",
      bodyHtml: `
        ${repoPath ? `<p class="mono muted" style="word-break:break-all">${RG.esc(repoPath)}</p>` : ""}
        ${rid ? `<p class="mono muted" id="ext-rad-url" style="word-break:break-all;font-size:11.5px;margin-top:4px">${RG.esc(rid)}</p>` : ""}
        <div style="display:flex;flex-direction:column;gap:8px;margin-top:10px">
          ${repoPath ? `<button class="btn btn-primary" id="ext-ed">Open in External Editor</button>` : ""}
          ${repoPath ? `<button class="btn" id="ext-term">Open in Terminal</button>` : ""}
          ${repoPath ? `<button class="btn" id="ext-files">Open in File Manager</button>` : ""}
          ${rid ? `<button class="btn ${repoPath ? "" : "btn-primary"}" id="ext-rad-web">Open Webpage on Radicle (Browser)</button>` : ""}
          ${repoPath ? `<button class="btn" id="ext-copy">Copy Local Path</button>` : ""}
        </div>
      `,
      buttons: [{ label: "Close" }],
      onMount: (m) => {
        if (repoPath) {
          m.querySelector("#ext-ed").onclick = async () => {
            const r = await RG.apiPost("/api/external/open", { path: repoPath, kind: "editor" });
            if (!r.ok) RG.toast(r.error, "err"); else RG.closeModal();
          };
          m.querySelector("#ext-term").onclick = async () => {
            const r = await RG.apiPost("/api/external/open", { path: repoPath, kind: "terminal" });
            if (!r.ok) RG.toast(r.error, "err"); else RG.closeModal();
          };
          m.querySelector("#ext-files").onclick = async () => {
            const r = await RG.apiPost("/api/external/open", { path: repoPath, kind: "files" });
            if (!r.ok) RG.toast(r.error, "err"); else RG.closeModal();
          };
          m.querySelector("#ext-copy").onclick = () => { RG.copyText(repoPath, "Copied path"); RG.closeModal(); };
        }
        if (rid) {
          RG.apiGet("/api/rad/web-url", { rid, path: repoPath || "" }).then((u) => {
            const el = m.querySelector("#ext-rad-url");
            if (el && u && u.ok && u.url) el.textContent = u.url;
          });
          m.querySelector("#ext-rad-web").onclick = async () => {
            const r = await RG.apiPost("/api/external/open", { path: repoPath, rid, kind: "radicle-web" });
            if (!r.ok) {
              RG.toast(r.error || "Failed to open Radicle webpage", "err");
            } else {
              RG.toast("Opened Radicle webpage in default browser", "ok", r.url || "");
              RG.closeModal();
            }
          };
        }
      },
    });
  }

  // ── Workspace & Radicle Modals ─────────────────────────────────────────

  function modalAddLocal() {
    RG.openModal({
      title: "Add Local Repository",
      bodyHtml: `
        <div class="form-group">
          <label class="form-label">Local Git / Radicle Repository Path</label>
          <div class="input-group">
            <input class="input mono" id="al-path" placeholder="/home/user/projects/my-repo" />
            <button class="btn" type="button" id="al-browse">Browse…</button>
          </div>
        </div>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Add Repository",
          cls: "btn-primary",
          onClick: async (m) => {
            const p = m.querySelector("#al-path").value.trim();
            if (!p) return false;
            const r = await RG.apiPost("/api/workspace/add", { path: p });
            if (!r.ok) { RG.toast(r.error || "Failed to add repo", "err"); return false; }
            RG.toast(`Added ${r.repository.name}`, "ok");
            await refreshAll();
          },
        },
      ],
      onMount: (m) => {
        m.querySelector("#al-browse").onclick = () => RG.pickPath(m.querySelector("#al-path"), "folder", "Select Git Repository Folder");
      },
    });
  }

  function modalCreateRepo() {
    RG.openModal({
      title: "Create New Repository (Git + Radicle)",
      width: "600px",
      bodyHtml: `
        <div class="form-group">
          <label class="form-label">Target Directory</label>
          <div class="input-group">
            <input class="input mono" id="cr-path" placeholder="/home/user/projects/new-app" />
            <button class="btn" type="button" id="cr-browse">Browse…</button>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Project Name</label><input class="input" id="cr-name" placeholder="new-app" /></div>
          <div class="form-group"><label class="form-label">Default Branch</label><input class="input mono" id="cr-br" value="main" /></div>
        </div>
        <div class="form-group"><label class="form-label">Description</label><input class="input" id="cr-desc" placeholder="A sovereign peer-to-peer project" /></div>
        <label class="checkbox-row" style="margin-bottom:8px"><input type="checkbox" id="cr-rad" checked /> Also initialize on Radicle (<code>rad init</code>)</label>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Visibility</label><select class="select" id="cr-vis"><option value="public">public</option><option value="private">private</option></select></div>
          <div class="form-group"><label class="form-label">Follow Scope</label><select class="select" id="cr-scope"><option value="all">all</option><option value="followed">followed</option></select></div>
        </div>
        <label class="checkbox-row"><input type="checkbox" id="cr-readme" checked /> Create initial README.md commit (required for <code>rad init</code>)</label>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Create Repository",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/git/init", {
              path: m.querySelector("#cr-path").value.trim(),
              name: m.querySelector("#cr-name").value.trim(),
              description: m.querySelector("#cr-desc").value.trim(),
              default_branch: m.querySelector("#cr-br").value.trim() || "main",
              also_rad_init: m.querySelector("#cr-rad").checked,
              visibility: m.querySelector("#cr-vis").value,
              scope: m.querySelector("#cr-scope").value,
              initial_readme: m.querySelector("#cr-readme").checked,
            });
            if (RG.handleCmdResult(r, "Created repository")) await refreshAll();
          },
        },
      ],
      onMount: (m) => {
        m.querySelector("#cr-browse").onclick = () => RG.pickPath(m.querySelector("#cr-path"), "folder", "Select Directory");
      },
    });
  }

  function modalRadInit() {
    const repo = RG.state.activeRepo;
    if (!repo) return RG.toast("Select a local Git repo first", "err");
    RG.openModal({
      title: `Initialize ${repo.name} on Radicle (rad init)`,
      width: "600px",
      bodyHtml: `
        <div class="form-row">
          <div class="form-group"><label class="form-label">Name (--name)</label><input class="input" id="ri-name" value="${RG.esc(repo.name)}" /></div>
          <div class="form-group"><label class="form-label">Default Branch</label><input class="input mono" id="ri-br" value="${RG.esc(repo.branch)}" /></div>
        </div>
        <div class="form-group"><label class="form-label">Description (--description)</label><input class="input" id="ri-desc" placeholder="Project description" /></div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Visibility</label><select class="select" id="ri-vis"><option value="public">public (--public)</option><option value="private">private (--private)</option></select></div>
          <div class="form-group"><label class="form-label">Follow Scope</label><select class="select" id="ri-scope"><option value="all">all</option><option value="followed">followed</option></select></div>
        </div>
        <div class="form-group"><label class="form-label">Existing RID (--existing, optional)</label><input class="input mono" id="ri-ex" placeholder="rad:z…" /></div>
        <div style="display:flex;gap:14px;flex-wrap:wrap">
          <label class="checkbox-row"><input type="checkbox" id="ri-up" checked /> --set-upstream</label>
          <label class="checkbox-row"><input type="checkbox" id="ri-sign" /> --setup-signing</label>
          <label class="checkbox-row"><input type="checkbox" id="ri-noseed" /> --no-seed</label>
        </div>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Run rad init",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/rad/init", {
              path: repo.path,
              name: m.querySelector("#ri-name").value.trim(),
              description: m.querySelector("#ri-desc").value.trim(),
              default_branch: m.querySelector("#ri-br").value.trim(),
              visibility: m.querySelector("#ri-vis").value,
              scope: m.querySelector("#ri-scope").value,
              existing: m.querySelector("#ri-ex").value.trim() || null,
              set_upstream: m.querySelector("#ri-up").checked,
              setup_signing: m.querySelector("#ri-sign").checked,
              no_seed: m.querySelector("#ri-noseed").checked,
            });
            if (RG.handleCmdResult(r, "Initialized on Radicle")) await refreshAll();
          },
        },
      ],
    });
  }

  function modalRadClone(presetRid = "", presetSeed = "") {
    RG.openModal({
      title: "Clone Radicle Repository (rad clone)",
      width: "620px",
      bodyHtml: `
        <div class="form-group"><label class="form-label">Repository ID (RID)</label><input class="input mono" id="rc-rid" value="${RG.esc(presetRid)}" placeholder="rad:z3gqcJUoA1n9HaHKufZs5FCSGgv5" /></div>
        <div class="form-group">
          <label class="form-label">Target Directory</label>
          <div class="input-group">
            <input class="input mono" id="rc-path" placeholder="/home/user/projects/cloned-repo" />
            <button class="btn" type="button" id="rc-browse">Browse…</button>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Scope (--scope)</label><select class="select" id="rc-scope"><option value="">default</option><option value="all">all</option><option value="followed">followed</option></select></div>
          <div class="form-group"><label class="form-label">Timeout (--timeout)</label><input class="input" id="rc-to" placeholder="30s" /></div>
          <div class="form-group"><label class="form-label">Signed Refs Level</label><select class="select" id="rc-srf"><option value="">default</option><option value="parent">parent (most secure)</option><option value="root">root</option><option value="none">none</option></select></div>
        </div>
        <div class="form-group"><label class="form-label">Seed NIDs (--seed, comma-separated, optional)</label><input class="input mono" id="rc-seeds" value="${RG.esc(presetSeed)}" placeholder="z6Mk…" /></div>
        <label class="checkbox-row"><input type="checkbox" id="rc-bare" /> Bare repository (--bare)</label>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Clone from Radicle",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/rad/clone", {
              rid: m.querySelector("#rc-rid").value.trim(),
              target_path: m.querySelector("#rc-path").value.trim() || null,
              scope: m.querySelector("#rc-scope").value || null,
              timeout: m.querySelector("#rc-to").value.trim() || null,
              signed_refs_feature_level: m.querySelector("#rc-srf").value || null,
              seeds: m.querySelector("#rc-seeds").value.split(",").map((s) => s.trim()).filter(Boolean),
              bare: m.querySelector("#rc-bare").checked,
            });
            if (RG.handleCmdResult(r, "Cloned Radicle repository")) await refreshAll();
          },
        },
      ],
      onMount: (m) => {
        m.querySelector("#rc-browse").onclick = () => RG.pickPath(m.querySelector("#rc-path"), "folder", "Select Clone Destination");
      },
    });
  }

  function modalRadCheckout(rid) {
    RG.openModal({
      title: `Checkout from Radicle Storage (rad checkout)`,
      bodyHtml: `
        <div class="form-group"><label class="form-label">RID</label><input class="input mono" id="rco-rid" value="${RG.esc(rid)}" /></div>
        <div class="form-group">
          <label class="form-label">Parent Directory (checkout creates repo folder inside)</label>
          <div class="input-group">
            <input class="input mono" id="rco-dir" placeholder="/home/user/Projetos" />
            <button class="btn" type="button" id="rco-browse">Browse…</button>
          </div>
        </div>
        <div class="form-group"><label class="form-label">Remote Peer DID (--remote, optional)</label><input class="input mono" id="rco-rem" placeholder="did:key:z6Mk…" /></div>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Checkout",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/rad/checkout", {
              rid: m.querySelector("#rco-rid").value.trim(),
              parent_dir: m.querySelector("#rco-dir").value.trim(),
              remote_did: m.querySelector("#rco-rem").value.trim() || null,
            });
            if (RG.handleCmdResult(r, "Checked out working copy")) await refreshAll();
          },
        },
      ],
      onMount: (m) => {
        m.querySelector("#rco-browse").onclick = () => RG.pickPath(m.querySelector("#rco-dir"), "folder", "Select Parent Directory");
      },
    });
  }

  function modalGitClone() {
    RG.openModal({
      title: "Clone Git Repository (git clone)",
      bodyHtml: `
        <div class="form-group"><label class="form-label">Git URL (HTTPS / SSH / local)</label><input class="input mono" id="gc-url" placeholder="https://github.com/org/repo.git" /></div>
        <div class="form-group">
          <label class="form-label">Target Directory</label>
          <div class="input-group">
            <input class="input mono" id="gc-dir" placeholder="/home/user/projects/repo" />
            <button class="btn" type="button" id="gc-browse">Browse…</button>
          </div>
        </div>
        <label class="checkbox-row"><input type="checkbox" id="gc-bare" /> Bare repository (--bare)</label>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Clone",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/git/clone", {
              url: m.querySelector("#gc-url").value.trim(),
              target_dir: m.querySelector("#gc-dir").value.trim(),
              bare: m.querySelector("#gc-bare").checked,
            });
            if (RG.handleCmdResult(r, "Cloned Git repository")) await refreshAll();
          },
        },
      ],
      onMount: (m) => {
        m.querySelector("#gc-browse").onclick = () => RG.pickPath(m.querySelector("#gc-dir"), "folder", "Select Clone Directory");
      },
    });
  }

  function modalCreateBranch() {
    const repoPath = RG.repoPath();
    if (!repoPath) return;
    RG.openModal({
      title: "Create New Branch",
      bodyHtml: `
        <div class="form-group"><label class="form-label">Branch Name</label><input class="input" id="cb-name" placeholder="feat/new-feature" /></div>
        <div class="form-group"><label class="form-label">Start Point (optional)</label><input class="input mono" id="cb-start" placeholder="HEAD" /></div>
        <label class="checkbox-row"><input type="checkbox" id="cb-co" checked /> Switch to new branch immediately</label>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Create Branch",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/git/branch/create", {
              path: repoPath,
              name: m.querySelector("#cb-name").value.trim(),
              start_point: m.querySelector("#cb-start").value.trim() || null,
              checkout: m.querySelector("#cb-co").checked,
            });
            if (RG.handleCmdResult(r, "Created branch")) await refreshAll();
          },
        },
      ],
    });
  }

  function modalAdvancedSync() {
    const rid = RG.currentRid();
    const repoPath = RG.repoPath();
    RG.openModal({
      title: "Advanced Radicle Sync (rad sync)",
      width: "600px",
      bodyHtml: `
        <div style="display:flex;gap:16px;margin-bottom:10px">
          <label class="checkbox-row"><input type="checkbox" id="sy-fetch" checked /> --fetch</label>
          <label class="checkbox-row"><input type="checkbox" id="sy-ann" checked /> --announce</label>
          <label class="checkbox-row"><input type="checkbox" id="sy-dbg" /> --debug</label>
          <label class="checkbox-row"><input type="checkbox" id="sy-inv" /> --inventory (standalone)</label>
        </div>
        <div class="form-group"><label class="form-label">Seeds (--seed, comma-separated NIDs or NID@host:port)</label><input class="input mono" id="sy-seeds" placeholder="optional" /></div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Replicas (--replicas)</label><input class="input" type="number" id="sy-rep" placeholder="3" /></div>
          <div class="form-group"><label class="form-label">Max Replicas (--max-replicas)</label><input class="input" type="number" id="sy-mrep" placeholder="optional" /></div>
          <div class="form-group"><label class="form-label">Timeout (--timeout)</label><input class="input" id="sy-to" placeholder="9s" /></div>
        </div>
        <div class="form-group">
          <label class="form-label">Signed Refs Feature Level</label>
          <select class="select" id="sy-srf">
            <option value="">default</option>
            <option value="parent">parent (most secure)</option>
            <option value="root">root</option>
            <option value="none">none</option>
          </select>
        </div>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Run rad sync",
          cls: "btn-primary",
          onClick: async (m) => {
            const r = await RG.apiPost("/api/rad/sync", {
              rid,
              path: repoPath,
              fetch: m.querySelector("#sy-fetch").checked,
              announce: m.querySelector("#sy-ann").checked,
              debug: m.querySelector("#sy-dbg").checked,
              inventory: m.querySelector("#sy-inv").checked,
              seeds: m.querySelector("#sy-seeds").value.split(",").map((s) => s.trim()).filter(Boolean),
              replicas: m.querySelector("#sy-rep").value ? parseInt(m.querySelector("#sy-rep").value, 10) : null,
              max_replicas: m.querySelector("#sy-mrep").value ? parseInt(m.querySelector("#sy-mrep").value, 10) : null,
              timeout: m.querySelector("#sy-to").value.trim() || null,
              signed_refs_feature_level: m.querySelector("#sy-srf").value || null,
            });
            RG.handleCmdResult(r, "Sync completed");
            await refreshAll();
          },
        },
      ],
    });
  }

  // ── Live CLI Activity Stream ───────────────────────────────────────────

  async function loadActivityHistory() {
    const res = await RG.apiGet("/api/activity", { limit: 100 });
    RG.state.cliEntries = (res.entries || []).reverse();
    renderCliDrawer();
  }

  function connectActivityStream() {
    activitySource = new EventSource("/api/stream/activity");
    activitySource.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "command" && msg.entry) {
          RG.state.cliEntries.unshift(msg.entry);
          if (RG.state.cliEntries.length > 200) RG.state.cliEntries.pop();
          renderCliDrawer();
        } else if (msg.type === "watch_update" && msg.watcher) {
          RG.toast(`rad watch (${msg.watcher.refstr}): ${msg.watcher.status}`, msg.watcher.status === "triggered" ? "ok" : "info", msg.watcher.output);
        }
      } catch {}
    };
  }

  function renderCliDrawer() {
    const countEl = document.getElementById("cli-count");
    if (countEl) countEl.textContent = String(RG.state.cliEntries.length);
    const body = document.getElementById("cli-drawer-body");
    if (!body) return;
    body.innerHTML = RG.state.cliEntries
      .map((e) => {
        const out = [e.stdout, e.stderr].filter(Boolean).join("\n").trim();
        return `<div class="cli-entry">
          <div class="cli-entry-head" onclick="this.nextElementSibling && this.nextElementSibling.classList.toggle('hidden')">
            <span class="badge ${e.ok ? "badge-open" : "badge-danger"}">${e.ok ? "0" : e.returncode}</span>
            <span style="flex:1;color:var(--text-primary)">$ ${RG.esc(e.display_cmd)}</span>
            <span class="muted">${e.duration_ms}ms</span>
          </div>
          ${out ? `<pre class="cli-entry-out hidden">${RG.esc(out)}</pre>` : ""}
        </div>`;
      })
      .join("") || `<div class="muted" style="padding:10px">No commands executed yet.</div>`;
  }

  return {
    init,
    refreshAll,
    refreshHeaderOnly,
    switchTab,
    modalAddLocal,
    modalCreateRepo,
    modalRadInit,
    modalRadClone,
    modalRadCheckout,
    modalGitClone,
    modalCreateBranch,
    modalAdvancedSync,
  };
})();

document.addEventListener("DOMContentLoaded", () => RG.app.init());
