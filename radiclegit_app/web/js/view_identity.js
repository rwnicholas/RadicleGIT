/* Repository Identity (rad id), Inspect (all 9 flags), Publish, Clean, Sync Status & Watch */

window.RG = window.RG || {};
RG.views = RG.views || {};

RG.views.identity = (function () {
  let activeSubtab = "id"; // id | inspect | sync | watch
  let inspectMode = "identity";

  async function render(container) {
    const rid = RG.currentRid();
    const repoPath = RG.repoPath();
    if (!rid) {
      container.innerHTML = `
        <div class="empty-state">
          <h3>No Radicle Repository Selected</h3>
          <p>Initialize the active Git repository with <code>rad init</code> or pick a Radicle repository from the top bar.</p>
          ${repoPath ? `<button class="btn btn-primary" id="id-init-btn">Initialize on Radicle (rad init)</button>` : ""}
        </div>`;
      const btn = container.querySelector("#id-init-btn");
      if (btn) btn.onclick = () => RG.app.modalRadInit();
      return;
    }

    container.innerHTML = `
      <div class="subtabs">
        <button class="subtab ${activeSubtab === "id" ? "active" : ""}" data-it="id">Identity &amp; Governance (rad id)</button>
        <button class="subtab ${activeSubtab === "inspect" ? "active" : ""}" data-it="inspect">Inspect &amp; Clean (rad inspect / clean)</button>
        <button class="subtab ${activeSubtab === "sync" ? "active" : ""}" data-it="sync">Sync Status (rad sync status)</button>
        <button class="subtab ${activeSubtab === "watch" ? "active" : ""}" data-it="watch">Ref Watchers (rad watch)</button>
      </div>
      <div class="page-scroll" id="id-body"><div class="loading-state">Loading…</div></div>
    `;

    container.querySelectorAll("[data-it]").forEach((t) => {
      t.onclick = () => {
        activeSubtab = t.dataset.it;
        render(container);
      };
    });

    const body = container.querySelector("#id-body");
    if (activeSubtab === "id") await renderIdTab(body, rid, repoPath, () => render(container));
    else if (activeSubtab === "inspect") await renderInspectTab(body, rid, repoPath);
    else if (activeSubtab === "sync") await renderSyncTab(body, rid, repoPath);
    else if (activeSubtab === "watch") await renderWatchTab(body, rid, repoPath);
  }

  async function renderIdTab(body, rid, repoPath, onRefresh) {
    const res = await RG.apiGet("/api/rad/id", { rid, path: repoPath });
    const ident = res.identity || {};
    const proj = (ident.payload && ident.payload["xyz.radicle.project"]) || {};
    const vis = res.visibility || "public";
    const delegates = ident.delegates || [];
    const allow = (ident.visibility && ident.visibility.allow) || [];

    const cobRevs = (res.cob && res.cob.data && res.cob.data.revisions) ? Object.entries(res.cob.data.revisions) : [];

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">${RG.esc(proj.name || rid)} <span class="badge ${vis.includes("private") ? "badge-warn" : "badge-open"}">${RG.esc(vis)}</span></h3>
            <div class="mono muted" style="margin-top:3px">${RG.esc(rid)}</div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn btn-sm" id="id-copy-rid">Copy RID</button>
            ${vis.includes("private") ? `<button class="btn btn-sm btn-success" id="id-publish">Publish (rad publish)</button>` : ""}
            <button class="btn btn-sm" id="id-cache">Re-cache (rad id cache)</button>
            <button class="btn btn-sm btn-primary" id="id-propose">+ Propose Identity Update (rad id update)</button>
          </div>
        </div>
        <div class="stats-grid" style="margin-top:10px;margin-bottom:6px">
          <div class="stat-card"><div class="stat-label">Default Branch</div><div class="stat-value" style="font-size:16px">${RG.esc(proj.defaultBranch || "main")}</div></div>
          <div class="stat-card"><div class="stat-label">Threshold</div><div class="stat-value" style="font-size:16px">${RG.esc(ident.threshold ?? 1)} / ${delegates.length}</div></div>
          <div class="stat-card"><div class="stat-label">Delegates</div><div class="stat-value" style="font-size:16px">${delegates.length}</div></div>
          <div class="stat-card"><div class="stat-label">Visibility</div><div class="stat-value" style="font-size:16px">${RG.esc(vis)}</div></div>
        </div>
        ${proj.description ? `<p class="muted">${RG.esc(proj.description)}</p>` : ""}
        <div class="form-label" style="margin-top:10px">Delegates</div>
        <pre class="code-block">${RG.esc(res.delegates_raw || delegates.join("\n"))}</pre>
        ${allow.length ? `<div class="form-label" style="margin-top:10px">Private Allow List</div><pre class="code-block">${RG.esc(allow.join("\n"))}</pre>` : ""}
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Identity Proposals &amp; Revisions (<code>rad id list</code>)</h3></div>
        ${cobRevs.length ? `
          <table class="data-table">
            <thead><tr><th>Revision</th><th>Title</th><th>State</th><th>Author</th><th>Actions</th></tr></thead>
            <tbody>
              ${cobRevs.map(([revId, rv]) => `<tr>
                <td class="mono">${RG.esc(revId.slice(0, 10))}</td>
                <td><strong>${RG.esc(rv.title || "(untitled)")}</strong><div class="muted" style="font-size:11.5px">${RG.esc((rv.description || "").slice(0, 80))}</div></td>
                <td><span class="badge badge-${rv.state === "accepted" ? "open" : rv.state === "rejected" ? "danger" : "warn"}">${RG.esc(rv.state || "active")}</span></td>
                <td class="mono">${RG.esc(RG.shortId(rv.author, 14))}</td>
                <td style="white-space:nowrap">
                  <button class="btn btn-xs" data-ida="show" data-rev="${RG.esc(revId)}">Show</button>
                  <button class="btn btn-xs btn-success" data-ida="accept" data-rev="${RG.esc(revId)}">Accept</button>
                  <button class="btn btn-xs btn-danger" data-ida="reject" data-rev="${RG.esc(revId)}">Reject</button>
                  <button class="btn btn-xs" data-ida="edit" data-rev="${RG.esc(revId)}" data-t="${RG.esc(rv.title || "")}" data-d="${RG.esc(rv.description || "")}">Edit</button>
                  <button class="btn btn-xs btn-danger" data-ida="redact" data-rev="${RG.esc(revId)}">Redact</button>
                </td>
              </tr>`).join("")}
            </tbody>
          </table>
        ` : `<pre class="code-block">${RG.esc(res.proposals_raw || "No identity proposals.")}</pre>`}
      </div>
    `;

    body.querySelector("#id-copy-rid").onclick = () => RG.copyText(rid, "Copied RID");
    const pubBtn = body.querySelector("#id-publish");
    if (pubBtn) {
      pubBtn.onclick = async () => {
        const r = await RG.apiPost("/api/rad/publish", { rid, path: repoPath });
        if (RG.handleCmdResult(r, "Published repository to public network")) onRefresh();
      };
    }
    body.querySelector("#id-cache").onclick = async () => {
      const r = await RG.apiPost("/api/rad/id/action", { action: "cache", rid, path: repoPath });
      if (RG.handleCmdResult(r, "Re-cached repository identity")) onRefresh();
    };
    body.querySelector("#id-propose").onclick = () => openUpdateProposalModal(rid, repoPath, ident, onRefresh);

    body.querySelectorAll("[data-ida]").forEach((b) => {
      b.onclick = async () => {
        const act = b.dataset.ida;
        const rev = b.dataset.rev;
        if (act === "show") {
          const r = await RG.apiPost("/api/rad/id/action", { action: "show", revision_id: rev, rid, path: repoPath });
          RG.openModal({
            title: `Identity Revision ${rev.slice(0, 10)}`,
            width: "680px",
            bodyHtml: `<pre class="code-block">${RG.esc(r.stdout || r.stderr)}</pre>`,
            buttons: [{ label: "Close" }],
          });
        } else if (act === "edit") {
          RG.openModal({
            title: `Edit Identity Proposal ${rev.slice(0, 10)}`,
            bodyHtml: `
              <div class="form-group"><label class="form-label">Title</label><input class="input" id="ide-t" value="${RG.esc(b.dataset.t || "")}" /></div>
              <div class="form-group"><label class="form-label">Description</label><textarea class="textarea" id="ide-d">${RG.esc(b.dataset.d || "")}</textarea></div>
            `,
            buttons: [
              { label: "Cancel" },
              {
                label: "Save Edit",
                cls: "btn-primary",
                onClick: async (m) => {
                  const r = await RG.apiPost("/api/rad/id/action", {
                    action: "edit",
                    revision_id: rev,
                    title: m.querySelector("#ide-t").value,
                    description: m.querySelector("#ide-d").value,
                    rid,
                    path: repoPath,
                  });
                  if (RG.handleCmdResult(r, "Edited proposal")) onRefresh();
                },
              },
            ],
          });
        } else {
          const r = await RG.apiPost("/api/rad/id/action", { action: act, revision_id: rev, rid, path: repoPath });
          if (RG.handleCmdResult(r, `Identity proposal ${act}ed`)) onRefresh();
        }
      };
    });
  }

  function openUpdateProposalModal(rid, repoPath, ident, onRefresh) {
    RG.openModal({
      title: "Propose Identity Update (rad id update)",
      width: "650px",
      bodyHtml: `
        <div class="form-group"><label class="form-label">Proposal Title (--title)</label><input class="input" id="idu-title" placeholder="e.g. Add maintainer delegate" /></div>
        <div class="form-group"><label class="form-label">Description (--description)</label><textarea class="textarea" id="idu-desc"></textarea></div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Add Delegates (--delegate, comma DIDs)</label><input class="input mono" id="idu-del-add" placeholder="did:key:z6Mk…" /></div>
          <div class="form-group"><label class="form-label">Rescind Delegates (--rescind, comma DIDs)</label><input class="input mono" id="idu-del-rm" placeholder="did:key:z6Mk…" /></div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Threshold (--threshold)</label><input class="input" type="number" min="1" id="idu-thresh" placeholder="${RG.esc(ident.threshold ?? 1)}" /></div>
          <div class="form-group">
            <label class="form-label">Visibility (--visibility)</label>
            <select class="select" id="idu-vis">
              <option value="">(unchanged)</option>
              <option value="public">public</option>
              <option value="private">private</option>
            </select>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Private Allow (--allow, comma DIDs)</label><input class="input mono" id="idu-allow" /></div>
          <div class="form-group"><label class="form-label">Private Disallow (--disallow, comma DIDs)</label><input class="input mono" id="idu-disallow" /></div>
        </div>
        <div class="form-group">
          <label class="form-label">Payload Update (--payload TYPE KEY JSON_VALUE, optional)</label>
          <div class="form-row">
            <input class="input mono" id="idu-p-type" placeholder="xyz.radicle.project" />
            <input class="input mono" id="idu-p-key" placeholder="description" />
            <input class="input mono" id="idu-p-val" placeholder='"New description"' />
          </div>
        </div>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Submit Proposal",
          cls: "btn-primary",
          onClick: async (m) => {
            const payloads = [];
            const pt = m.querySelector("#idu-p-type").value.trim();
            const pk = m.querySelector("#idu-p-key").value.trim();
            const pv = m.querySelector("#idu-p-val").value.trim();
            if (pt && pk && pv) payloads.push({ type: pt, key: pk, value: pv });
            const r = await RG.apiPost("/api/rad/id/action", {
              action: "update",
              rid,
              path: repoPath,
              title: m.querySelector("#idu-title").value.trim(),
              description: m.querySelector("#idu-desc").value.trim(),
              delegates_add: m.querySelector("#idu-del-add").value.split(",").map((s) => s.trim()).filter(Boolean),
              delegates_rescind: m.querySelector("#idu-del-rm").value.split(",").map((s) => s.trim()).filter(Boolean),
              threshold: m.querySelector("#idu-thresh").value.trim() || null,
              visibility: m.querySelector("#idu-vis").value || null,
              allow: m.querySelector("#idu-allow").value.split(",").map((s) => s.trim()).filter(Boolean),
              disallow: m.querySelector("#idu-disallow").value.split(",").map((s) => s.trim()).filter(Boolean),
              payloads,
            });
            if (RG.handleCmdResult(r, "Created identity proposal")) onRefresh();
          },
        },
      ],
    });
  }

  async function renderInspectTab(body, rid, repoPath) {
    const modes = ["identity", "payload", "delegates", "history", "policy", "refs", "sigrefs", "visibility", "rid"];
    const res = await RG.apiGet("/api/rad/inspect", { rid, path: repoPath, mode: inspectMode });

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Repository Inspector (<code>rad inspect --${RG.esc(inspectMode)}</code>)</h3>
          <button class="btn btn-sm btn-danger" id="btn-rad-clean" title="rad clean <RID>">Clean Non-Delegate Remotes (rad clean)</button>
        </div>
        <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:12px">
          ${modes.map((m) => `<button class="btn btn-xs ${inspectMode === m ? "btn-primary" : ""}" data-im="${m}">--${m}</button>`).join("")}
        </div>
        <pre class="code-block">${RG.esc(res.raw || res.stderr || "(empty)")}</pre>
      </div>
    `;

    body.querySelectorAll("[data-im]").forEach((b) => {
      b.onclick = () => {
        inspectMode = b.dataset.im;
        renderInspectTab(body, rid, repoPath);
      };
    });

    body.querySelector("#btn-rad-clean").onclick = () => {
      RG.openModal({
        title: "Clean Repository Remotes (rad clean)",
        bodyHtml: `<p>Remove all non-delegate, non-operator remotes from local Radicle storage for <code>${RG.esc(rid)}</code>?</p>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Run rad clean",
            cls: "btn-danger",
            onClick: async () => {
              const r = await RG.apiPost("/api/rad/clean", { rid });
              RG.handleCmdResult(r, "Cleaned repository remotes");
            },
          },
        ],
      });
    };
  }

  async function renderSyncTab(body, rid, repoPath, sortBy = "status") {
    const res = await RG.apiGet("/api/rad/sync/status", { rid, path: repoPath, sort_by: sortBy });
    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Repository Sync Status (<code>rad sync status</code>)</h3>
          <div style="display:flex;gap:6px">
            <select class="select" id="ss-sort" style="width:auto;padding:3px 8px">
              <option value="status" ${sortBy === "status" ? "selected" : ""}>Sort: Status</option>
              <option value="alias" ${sortBy === "alias" ? "selected" : ""}>Sort: Alias</option>
              <option value="nid" ${sortBy === "nid" ? "selected" : ""}>Sort: NID</option>
            </select>
            <button class="btn btn-sm btn-primary" id="ss-sync-now">Sync Now</button>
            <button class="btn btn-sm" id="ss-sync-adv">Sync Options…</button>
          </div>
        </div>
        <pre class="code-block">${RG.esc(res.raw || res.stderr || "(no sync status records)")}</pre>
      </div>`;

    body.querySelector("#ss-sort").onchange = (e) => renderSyncTab(body, rid, repoPath, e.target.value);
    body.querySelector("#ss-sync-now").onclick = async () => {
      const r = await RG.apiPost("/api/rad/sync", { rid, path: repoPath, fetch: true, announce: true });
      RG.handleCmdResult(r, "Synced repository");
      renderSyncTab(body, rid, repoPath, sortBy);
    };
    body.querySelector("#ss-sync-adv").onclick = () => RG.app.modalAdvancedSync();
  }

  async function renderWatchTab(body, rid, repoPath) {
    const res = await RG.apiGet("/api/rad/watch/list");
    const watchers = res.watchers || [];

    body.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Start Reference Watcher (<code>rad watch</code>)</h3></div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Git Ref (--refstr, required)</label><input class="input mono" id="w-ref" value="refs/heads/main" /></div>
          <div class="form-group"><label class="form-label">Target OID (--target, optional)</label><input class="input mono" id="w-target" placeholder="Wait until ref reaches SHA" /></div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Namespace NID (--node, optional)</label><input class="input mono" id="w-node" placeholder="Defaults to self NID" /></div>
          <div class="form-group"><label class="form-label">Interval ms (--interval)</label><input class="input" type="number" id="w-int" value="1000" /></div>
          <div class="form-group"><label class="form-label">Timeout (--timeout, optional)</label><input class="input" id="w-to" placeholder="e.g. 5min" /></div>
        </div>
        <button class="btn btn-primary btn-sm" id="btn-start-watch">Start rad watch</button>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Active &amp; Recent Watchers (${watchers.length})</h3></div>
        <table class="data-table">
          <thead><tr><th>ID</th><th>Ref</th><th>Status</th><th>Output</th><th>Actions</th></tr></thead>
          <tbody>
            ${watchers.map((w) => `<tr>
              <td class="mono">${RG.esc(w.id)}</td>
              <td class="mono">${RG.esc(w.refstr)}</td>
              <td><span class="badge ${w.status === "watching" ? "badge-accent" : w.status === "triggered" ? "badge-open" : "badge-muted"}">${RG.esc(w.status)}</span></td>
              <td class="mono">${RG.esc((w.output || "").slice(0, 100))}</td>
              <td>${w.status === "watching" ? `<button class="btn btn-xs btn-danger" data-wstop="${RG.esc(w.id)}">Stop</button>` : "—"}</td>
            </tr>`).join("") || `<tr><td colspan="5" class="muted">No watchers started.</td></tr>`}
          </tbody>
        </table>
      </div>
    `;

    body.querySelector("#btn-start-watch").onclick = async () => {
      const refstr = body.querySelector("#w-ref").value.trim();
      if (!refstr) return RG.toast("--refstr is required", "err");
      const r = await RG.apiPost("/api/rad/watch/start", {
        rid,
        path: repoPath,
        refstr,
        target: body.querySelector("#w-target").value.trim() || null,
        node: body.querySelector("#w-node").value.trim() || null,
        interval: parseInt(body.querySelector("#w-int").value || "1000", 10),
        timeout: body.querySelector("#w-to").value.trim() || null,
      });
      if (r.ok) {
        RG.toast(`Started watcher on ${refstr}`, "ok");
        renderWatchTab(body, rid, repoPath);
      }
    };

    body.querySelectorAll("[data-wstop]").forEach((b) => {
      b.onclick = async () => {
        await RG.apiPost("/api/rad/watch/stop", { id: b.dataset.wstop });
        renderWatchTab(body, rid, repoPath);
      };
    });
  }

  return { render };
})();
