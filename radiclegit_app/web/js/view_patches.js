/* Complete Radicle Patches workspace (all 18 `rad patch` commands + git push/merge) */

window.RG = window.RG || {};
RG.views = RG.views || {};

RG.views.patches = (function () {
  let stateFilter = "all";
  let authoredOnly = false;
  let searchText = "";
  let selectedPatchId = null;
  let selectedRevisionId = null;
  let detailTab = "discussion"; // discussion | diff | raw

  function renderNotRad(container) {
    const repoPath = RG.repoPath();
    container.innerHTML = `
      <div class="empty-state">
        <h3>Not a Radicle Repository Yet</h3>
        <p style="max-width:460px">Patches are Radicle's peer-to-peer Git-native pull requests. Initialize this repository on Radicle or select a Radicle repository from the top bar.</p>
        ${repoPath ? `<button class="btn btn-primary" id="btn-init-rad-from-patch">Initialize on Radicle (rad init)</button>` : ""}
      </div>`;
    const btn = container.querySelector("#btn-init-rad-from-patch");
    if (btn) btn.onclick = () => RG.app.modalRadInit();
  }

  async function render(container) {
    const rid = RG.currentRid();
    const repoPath = RG.repoPath();
    if (!rid) return renderNotRad(container);

    const res = await RG.apiGet("/api/rad/patches", {
      rid,
      path: repoPath,
      state: stateFilter,
      authored: authoredOnly ? "1" : "0",
    });

    const patches = (res.patches || []).filter(
      (p) => !searchText || p.title.toLowerCase().includes(searchText.toLowerCase()) || p.id.includes(searchText)
    );

    const openCount = (res.patches || []).filter((p) => p.state === "open").length;
    const badge = document.getElementById("nav-patches-badge");
    if (badge) {
      badge.textContent = String(openCount);
      badge.classList.toggle("hidden", openCount === 0);
    }

    if (!selectedPatchId || !patches.some((p) => p.id === selectedPatchId)) {
      selectedPatchId = patches.length ? patches[0].id : null;
      selectedRevisionId = null;
    }

    container.innerHTML = `
      <div class="split-view">
        <div class="left-pane left-pane-wide">
          <div class="pane-header">
            <h2 style="flex:1">Patches</h2>
            <button class="btn btn-xs" id="btn-patch-cache" title="rad patch cache">Re-cache</button>
            <button class="btn btn-sm btn-primary" id="btn-new-patch">+ New Patch</button>
          </div>
          <div style="padding:8px 10px;border-bottom:1px solid var(--border);display:flex;flex-direction:column;gap:6px;background:var(--bg-elevated)">
            <input class="input" id="patch-search" placeholder="Filter patches…" value="${RG.esc(searchText)}" />
            <div style="display:flex;gap:4px;flex-wrap:wrap;align-items:center">
              ${["all", "open", "draft", "merged", "archived"].map((st) => `
                <button class="btn btn-xs ${stateFilter === st ? "btn-primary" : ""}" data-pst="${st}">${st}</button>
              `).join("")}
              <label class="checkbox-row" style="margin-left:auto"><input type="checkbox" id="patch-authored" ${authoredOnly ? "checked" : ""} /> Mine</label>
            </div>
          </div>
          <div class="pane-scroll" id="patch-list">
            ${patches.length === 0 ? `<div class="empty-state" style="padding:24px"><p>No patches match this filter.</p></div>` : ""}
          </div>
        </div>
        <div class="right-pane" id="patch-detail">
          <div class="empty-state"><p>Select a patch to inspect revisions, diffs, and reviews.</p></div>
        </div>
      </div>
    `;

    container.querySelector("#btn-new-patch").onclick = () => openCreatePatchModal();
    container.querySelector("#btn-patch-cache").onclick = async () => {
      const r = await RG.apiPost("/api/rad/patch/action", { action: "cache", rid, path: repoPath });
      if (RG.handleCmdResult(r, "Re-cached patches")) render(container);
    };
    const sEl = container.querySelector("#patch-search");
    sEl.oninput = () => {
      searchText = sEl.value;
      render(container);
    };
    container.querySelectorAll("[data-pst]").forEach((b) => {
      b.onclick = () => {
        stateFilter = b.dataset.pst;
        render(container);
      };
    });
    container.querySelector("#patch-authored").onchange = (e) => {
      authoredOnly = e.target.checked;
      render(container);
    };

    const listEl = container.querySelector("#patch-list");
    for (const p of patches) {
      const row = document.createElement("div");
      row.className = `item-row ${p.id === selectedPatchId ? "selected" : ""}`;
      row.innerHTML = `
        <div class="item-title">${RG.esc(p.title)}</div>
        <div class="item-meta">
          <span class="badge badge-${RG.esc(p.state)}">${RG.esc(p.state)}</span>
          <span class="mono">${RG.esc(p.short_id)}</span>
          <span>by ${RG.esc(RG.shortId(p.author, 12))}</span>
          <span>· ${p.revision_count} rev</span>
          <span>· ${p.review_count} revw</span>
          <span>· ${p.comment_count} cmt</span>
        </div>
        ${p.labels.length ? `<div style="margin-top:4px;display:flex;gap:4px;flex-wrap:wrap">${p.labels.map((l) => `<span class="badge badge-muted">${RG.esc(l)}</span>`).join("")}</div>` : ""}
      `;
      row.onclick = () => {
        selectedPatchId = p.id;
        selectedRevisionId = null;
        render(container);
      };
      listEl.appendChild(row);
    }

    if (selectedPatchId) {
      await renderDetail(container.querySelector("#patch-detail"), rid, repoPath, selectedPatchId, () => render(container));
    }
  }

  async function renderDetail(el, rid, repoPath, patchId, onRefresh) {
    el.innerHTML = `<div class="loading-state">Loading patch ${RG.esc(patchId.slice(0, 7))}…</div>`;
    const res = await RG.apiGet("/api/rad/patch", { id: patchId, rid, path: repoPath });
    if (!res.ok || !res.data) {
      el.innerHTML = `<div class="empty-state"><p>${RG.esc(res.stderr || "Unable to load patch")}</p></div>`;
      return;
    }

    const p = res.data;
    const status = (p.state && p.state.status) || "open";
    const revsObj = p.revisions || {};
    const revisions = Object.values(revsObj)
      .filter((r) => r && typeof r === "object")
      .sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0));
    if (!selectedRevisionId || !revisions.some((r) => r.id === selectedRevisionId)) {
      selectedRevisionId = revisions.length ? revisions[revisions.length - 1].id : patchId;
    }
    const activeRev = revisions.find((r) => r.id === selectedRevisionId) || revisions[0];

    const labels = p.labels || [];
    const assignees = p.assignees || [];

    el.innerHTML = `
      <div class="pane-header" style="flex-direction:column;align-items:stretch;gap:8px">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <span class="badge badge-${RG.esc(status)}">${RG.esc(status.toUpperCase())}</span>
              <h2 style="font-size:15.5px">${RG.esc(p.title || "(untitled)")}</h2>
              <span class="mono muted" title="${RG.esc(patchId)}">#${RG.esc(patchId.slice(0, 7))}</span>
            </div>
            <div class="item-meta" style="margin-top:5px">
              <span>Author: <code title="${RG.esc(p.author && p.author.id)}">${RG.esc(RG.shortId(p.author && p.author.id, 18))}</code></span>
              <span>Target: <code>${RG.esc(p.target || "delegates")}</code></span>
              <span>Labels: ${labels.map((l) => `<span class="badge badge-accent">${RG.esc(l)}</span>`).join(" ") || "<span class='muted'>none</span>"}</span>
              <span>Assignees: ${assignees.map((a) => `<span class="badge badge-muted">${RG.esc(RG.shortId(a, 12))}</span>`).join(" ") || "<span class='muted'>none</span>"}</span>
            </div>
          </div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end">
            ${repoPath ? `<button class="btn btn-xs btn-primary" id="pa-checkout">Checkout</button>` : ""}
            ${repoPath ? `<button class="btn btn-xs btn-success" id="pa-merge">Merge via Git</button>` : ""}
            ${repoPath ? `<button class="btn btn-xs" id="pa-push-rev">Push Revision</button>` : ""}
            <button class="btn btn-xs" id="pa-review">Review</button>
            <button class="btn btn-xs" id="pa-edit">Edit</button>
            <button class="btn btn-xs" id="pa-update">Update Meta</button>
            <button class="btn btn-xs" id="pa-labels">Labels</button>
            <button class="btn btn-xs" id="pa-assign">Assignees</button>
            <button class="btn btn-xs" id="pa-react">React</button>
            ${status === "draft"
              ? `<button class="btn btn-xs btn-success" id="pa-ready">Mark Ready</button>`
              : status === "open"
              ? `<button class="btn btn-xs" id="pa-draft">Convert to Draft</button>`
              : ""}
            ${status === "archived"
              ? `<button class="btn btn-xs" id="pa-unarchive">Unarchive</button>`
              : `<button class="btn btn-xs" id="pa-archive">Archive</button>`}
            ${repoPath ? `<button class="btn btn-xs" id="pa-set">Set Upstream</button>` : ""}
            <button class="btn btn-xs btn-danger" id="pa-delete">Delete</button>
          </div>
        </div>

        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <span class="muted" style="font-size:11.5px">Revision:</span>
          <select class="select" id="pa-rev-select" style="width:auto;min-width:220px;padding:3px 8px">
            ${revisions.map((r, i) => `<option value="${RG.esc(r.id)}" ${r.id === selectedRevisionId ? "selected" : ""}>R${i + 1} · ${RG.esc(r.id.slice(0, 7))} (${RG.esc((r.oid || "").slice(0, 7))})</option>`).join("")}
          </select>
          ${activeRev ? `<span class="mono muted" style="font-size:11px">base ${RG.esc((activeRev.base || "").slice(0, 7))} → head ${RG.esc((activeRev.oid || "").slice(0, 7))}</span>` : ""}
          ${activeRev && revisions.length > 1 ? `<button class="btn btn-xs btn-danger" id="pa-redact-rev" title="rad patch redact">Redact Revision</button>` : ""}
          <label class="checkbox-row" style="margin-left:auto"><input type="checkbox" id="pa-announce" ${RG.state.announceDefault ? "checked" : ""} /> Announce</label>
        </div>
      </div>

      <div class="subtabs">
        <button class="subtab ${detailTab === "discussion" ? "active" : ""}" data-ptab="discussion">Discussion &amp; Reviews</button>
        <button class="subtab ${detailTab === "diff" ? "active" : ""}" data-ptab="diff">Diff (rad patch diff)</button>
        <button class="subtab ${detailTab === "raw" ? "active" : ""}" data-ptab="raw">CLI Output &amp; COB JSON</button>
      </div>
      <div class="pane-scroll" id="patch-tab-body" style="padding:14px 16px"></div>
    `;

    const getAnnounce = () => el.querySelector("#pa-announce").checked;
    const doAction = async (action, extra, okMsg) => {
      const r = await RG.apiPost("/api/rad/patch/action", {
        action,
        patch_id: patchId,
        revision_id: selectedRevisionId,
        rid,
        path: repoPath,
        announce: getAnnounce(),
        ...extra,
      });
      if (RG.handleCmdResult(r, okMsg)) onRefresh();
    };

    el.querySelector("#pa-rev-select").onchange = (e) => {
      selectedRevisionId = e.target.value;
      renderDetail(el, rid, repoPath, patchId, onRefresh);
    };
    el.querySelectorAll("[data-ptab]").forEach((t) => {
      t.onclick = () => {
        detailTab = t.dataset.ptab;
        renderDetail(el, rid, repoPath, patchId, onRefresh);
      };
    });

    // Wire action buttons
    const btnCo = el.querySelector("#pa-checkout");
    if (btnCo) {
      btnCo.onclick = () => {
        RG.openModal({
          title: `Checkout Patch #${patchId.slice(0, 7)}`,
          bodyHtml: `
            <div class="form-group"><label class="form-label">Revision ID (optional)</label><input class="input mono" id="co-rev" value="${RG.esc(selectedRevisionId || "")}" /></div>
            <div class="form-group"><label class="form-label">Local Branch Name (optional)</label><input class="input" id="co-name" placeholder="patch/${RG.esc(patchId.slice(0, 7))}" /></div>
            <div class="form-group"><label class="form-label">Upstream Remote (optional)</label><input class="input" id="co-rem" placeholder="rad" /></div>
            <label class="checkbox-row"><input type="checkbox" id="co-force" /> Force overwrite existing branch (--force)</label>
          `,
          buttons: [
            { label: "Cancel" },
            {
              label: "Checkout Patch",
              cls: "btn-primary",
              onClick: async (m) => {
                await doAction("checkout", {
                  revision_id: m.querySelector("#co-rev").value.trim(),
                  name: m.querySelector("#co-name").value.trim(),
                  remote: m.querySelector("#co-rem").value.trim(),
                  force: m.querySelector("#co-force").checked,
                }, "Checked out patch branch");
                RG.app.refreshAll();
              },
            },
          ],
        });
      };
    }

    const btnMerge = el.querySelector("#pa-merge");
    if (btnMerge) {
      btnMerge.onclick = () => {
        const defaultBranch = (RG.state.activeRepo && RG.state.activeRepo.branch) || "main";
        RG.openModal({
          title: `Merge Patch #${patchId.slice(0, 7)} via Git`,
          bodyHtml: `
            <p class="muted">In Radicle, merging a patch means merging its head commit into your default branch and pushing to <code>rad</code>. Radicle automatically marks the patch as <strong>merged</strong>.</p>
            <div class="form-group"><label class="form-label">Patch Revision Head Commit</label><input class="input mono" id="mg-oid" value="${RG.esc(activeRev ? activeRev.oid : "")}" /></div>
            <div class="form-group"><label class="form-label">Target Branch to Checkout First</label><input class="input" id="mg-branch" value="${RG.esc(defaultBranch)}" /></div>
            <div class="form-group">
              <label class="form-label">Merge Strategy</label>
              <select class="select" id="mg-mode">
                <option value="default">Standard git merge</option>
                <option value="ff">Fast-forward only (--ff-only)</option>
                <option value="noff">Create merge commit (--no-ff)</option>
                <option value="squash">Squash (--squash)</option>
              </select>
            </div>
            <label class="checkbox-row"><input type="checkbox" id="mg-push" checked /> Push target branch to <code>rad</code> after merge</label>
          `,
          buttons: [
            { label: "Cancel" },
            {
              label: "Merge Patch",
              cls: "btn-primary",
              onClick: async (m) => {
                const targetBr = m.querySelector("#mg-branch").value.trim();
                const oid = m.querySelector("#mg-oid").value.trim();
                const mode = m.querySelector("#mg-mode").value;
                const doPush = m.querySelector("#mg-push").checked;
                // Fetch rad first so OID is present locally
                await RG.apiPost("/api/git/fetch", { path: repoPath, remote: "rad" });
                const co = await RG.apiPost("/api/git/checkout", { path: repoPath, ref: targetBr });
                if (!co.ok) { RG.handleCmdResult(co); return false; }
                const mg = await RG.apiPost("/api/git/merge", {
                  path: repoPath,
                  ref: oid,
                  ff_only: mode === "ff",
                  no_ff: mode === "noff",
                  squash: mode === "squash",
                });
                if (!RG.handleCmdResult(mg, `Merged ${oid.slice(0, 7)} into ${targetBr}`)) return false;
                if (doPush && mode !== "squash") {
                  const ps = await RG.apiPost("/api/git/push", { path: repoPath, remote: "rad", refspec: targetBr });
                  RG.handleCmdResult(ps, `Pushed ${targetBr} to rad`);
                }
                await RG.app.refreshAll();
              },
            },
          ],
        });
      };
    }

    const btnPushRev = el.querySelector("#pa-push-rev");
    if (btnPushRev) {
      btnPushRev.onclick = () => openCreatePatchModal({ patchId, title: "", description: "" });
    }

    el.querySelector("#pa-review").onclick = () => {
      RG.openModal({
        title: `Review Revision ${(selectedRevisionId || "").slice(0, 7)}`,
        bodyHtml: `
          <div class="form-group">
            <label class="form-label">Verdict</label>
            <select class="select" id="rv-verdict">
              <option value="accept">Accept (--accept)</option>
              <option value="reject">Reject (--reject)</option>
              <option value="comment">Comment only</option>
            </select>
          </div>
          <div class="form-group"><label class="form-label">Review Summary</label><textarea class="textarea" id="rv-msg" placeholder="Write your review feedback…"></textarea></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Submit Review",
            cls: "btn-primary",
            onClick: async (m) => {
              await doAction("review", {
                verdict: m.querySelector("#rv-verdict").value,
                message: m.querySelector("#rv-msg").value,
              }, "Submitted patch review");
            },
          },
        ],
      });
    };

    el.querySelector("#pa-edit").onclick = () => {
      RG.openModal({
        title: `Edit Patch / Revision (rad patch edit)`,
        bodyHtml: `
          <div class="form-group"><label class="form-label">Title</label><input class="input" id="pe-title" value="${RG.esc(p.title || "")}" /></div>
          <div class="form-group"><label class="form-label">Description / Revision Message</label><textarea class="textarea" id="pe-msg"></textarea></div>
          <label class="checkbox-row"><input type="checkbox" id="pe-rev-only" /> Edit only selected revision (${RG.esc((selectedRevisionId || "").slice(0, 7))})</label>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Save Edit",
            cls: "btn-primary",
            onClick: async (m) => {
              const revOnly = m.querySelector("#pe-rev-only").checked;
              await doAction("edit", {
                revision_id: revOnly ? selectedRevisionId : "",
                title: revOnly ? "" : m.querySelector("#pe-title").value,
                message: m.querySelector("#pe-msg").value,
              }, "Edited patch");
            },
          },
        ],
      });
    };

    el.querySelector("#pa-update").onclick = () => {
      RG.openModal({
        title: `Update Patch Metadata (rad patch update)`,
        bodyHtml: `
          <div class="form-group"><label class="form-label">Base Commit / Revspec (--base, optional)</label><input class="input mono" id="pu-base" placeholder="e.g. main or commit SHA" /></div>
          <div class="form-group"><label class="form-label">Update Message</label><textarea class="textarea" id="pu-msg"></textarea></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Update Patch",
            cls: "btn-primary",
            onClick: async (m) => {
              await doAction("update", {
                base: m.querySelector("#pu-base").value.trim(),
                message: m.querySelector("#pu-msg").value,
              }, "Updated patch");
            },
          },
        ],
      });
    };

    el.querySelector("#pa-labels").onclick = () => {
      RG.openModal({
        title: "Manage Patch Labels (rad patch label)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Add Labels (comma-separated)</label><input class="input" id="pl-add" placeholder="bug, performance, needs-review" /></div>
          <div class="form-group"><label class="form-label">Remove Labels (comma-separated)</label><input class="input" id="pl-del" placeholder="${RG.esc(labels.join(", "))}" /></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Apply Labels",
            cls: "btn-primary",
            onClick: async (m) => {
              await doAction("label", {
                add: m.querySelector("#pl-add").value.split(",").map((s) => s.trim()).filter(Boolean),
                delete: m.querySelector("#pl-del").value.split(",").map((s) => s.trim()).filter(Boolean),
              }, "Updated labels");
            },
          },
        ],
      });
    };

    el.querySelector("#pa-assign").onclick = () => {
      RG.openModal({
        title: "Manage Patch Assignees (rad patch assign)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Add Assignee DIDs (comma-separated)</label><input class="input mono" id="pa-add" placeholder="did:key:z6Mk…" /></div>
          <div class="form-group"><label class="form-label">Remove Assignee DIDs (comma-separated)</label><input class="input mono" id="pa-del" placeholder="${RG.esc(assignees.join(", "))}" /></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Apply Assignees",
            cls: "btn-primary",
            onClick: async (m) => {
              await doAction("assign", {
                add: m.querySelector("#pa-add").value.split(",").map((s) => s.trim()).filter(Boolean),
                delete: m.querySelector("#pa-del").value.split(",").map((s) => s.trim()).filter(Boolean),
              }, "Updated assignees");
            },
          },
        ],
      });
    };

    el.querySelector("#pa-react").onclick = () => {
      RG.openModal({
        title: "React to Patch Revision (rad patch react)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Emoji</label><input class="input" id="pr-emoji" value="👍" /></div>
          <label class="checkbox-row"><input type="checkbox" id="pr-undo" /> Remove reaction (--undo)</label>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Apply Reaction",
            cls: "btn-primary",
            onClick: async (m) => {
              await doAction("react", {
                emoji: m.querySelector("#pr-emoji").value.trim() || "👍",
                undo: m.querySelector("#pr-undo").checked,
              }, "Updated reaction");
            },
          },
        ],
      });
    };

    const btnReady = el.querySelector("#pa-ready");
    if (btnReady) btnReady.onclick = () => doAction("ready", { undo: false }, "Marked patch ready");
    const btnDraft = el.querySelector("#pa-draft");
    if (btnDraft) btnDraft.onclick = () => doAction("ready", { undo: true }, "Converted patch to draft");
    const btnArch = el.querySelector("#pa-archive");
    if (btnArch) btnArch.onclick = () => doAction("archive", { undo: false }, "Archived patch");
    const btnUnarch = el.querySelector("#pa-unarchive");
    if (btnUnarch) btnUnarch.onclick = () => doAction("archive", { undo: true }, "Unarchived patch");

    const btnSet = el.querySelector("#pa-set");
    if (btnSet) {
      btnSet.onclick = () => {
        RG.openModal({
          title: "Set Patch Upstream Branch (rad patch set)",
          bodyHtml: `<div class="form-group"><label class="form-label">Remote Name (optional)</label><input class="input" id="ps-rem" placeholder="rad" /></div>`,
          buttons: [
            { label: "Cancel" },
            {
              label: "Set Upstream",
              cls: "btn-primary",
              onClick: async (m) => {
                await doAction("set", { remote: m.querySelector("#ps-rem").value.trim() }, "Set upstream for patch");
              },
            },
          ],
        });
      };
    }

    const btnRedact = el.querySelector("#pa-redact-rev");
    if (btnRedact) {
      btnRedact.onclick = () => {
        RG.openModal({
          title: "Redact Revision?",
          bodyHtml: `<p>Redact revision <code>${RG.esc(selectedRevisionId)}</code> using <code>rad patch redact</code>?</p>`,
          buttons: [
            { label: "Cancel" },
            { label: "Redact", cls: "btn-danger", onClick: () => doAction("redact", {}, "Redacted revision") },
          ],
        });
      };
    }

    el.querySelector("#pa-delete").onclick = () => {
      RG.openModal({
        title: "Delete Patch?",
        bodyHtml: `<p>Delete your local patch data for <code>${RG.esc(patchId)}</code> using <code>rad patch delete</code>?</p>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Delete Patch",
            cls: "btn-danger",
            onClick: async () => {
              await doAction("delete", {}, "Deleted patch");
              selectedPatchId = null;
            },
          },
        ],
      });
    };

    // Render active sub-tab
    const bodyEl = el.querySelector("#patch-tab-body");

    if (detailTab === "diff") {
      bodyEl.innerHTML = `<div class="loading-state">Loading patch diff…</div>`;
      const dRes = await RG.apiGet("/api/rad/patch/diff", { id: patchId, rid, path: repoPath, revision: selectedRevisionId });
      RG.diff.render(bodyEl, dRes.diff || "", { mode: RG.state.diffMode, emptyText: dRes.stderr || "Empty diff." });
      return;
    }

    if (detailTab === "raw") {
      bodyEl.innerHTML = `
        <div class="card">
          <div class="card-header"><h3 class="card-title"><code>rad patch show --verbose</code></h3></div>
          <pre class="code-block">${RG.esc(res.cli_output || "")}</pre>
        </div>
        <div class="card">
          <div class="card-header"><h3 class="card-title">Structured COB JSON (<code>xyz.radicle.patch</code>)</h3></div>
          <pre class="code-block">${RG.esc(JSON.stringify(p, null, 2))}</pre>
        </div>`;
      return;
    }

    // Discussion & Reviews tab
    const descArr = (activeRev && activeRev.description) || [];
    const latestDesc = descArr.length ? descArr[descArr.length - 1].body : "";
    const revReactions = (activeRev && activeRev.reactions) || [];
    const commentsMap = (activeRev && activeRev.discussion && activeRev.discussion.comments) || {};
    const comments = Object.entries(commentsMap)
      .filter(([, c]) => c && typeof c === "object")
      .map(([cid, c]) => ({ id: cid, ...c }))
      .sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0));

    const reviewsObj = (activeRev && activeRev.reviews) || {};
    const reviews = Object.entries(reviewsObj).map(([ridKey, rv]) => ({ id: rv.id || ridKey, ...rv }));

    bodyEl.innerHTML = `
      <div class="thread-card">
        <div class="thread-header">
          <strong>Revision Description</strong>
          <span class="muted">${RG.fmtTime(activeRev && activeRev.timestamp)}</span>
        </div>
        <div class="thread-body">${RG.esc(latestDesc || "(No description)")}</div>
        ${revReactions.length ? `<div class="thread-footer">${revReactions.map((rx) => `<span class="reaction-pill">${RG.esc(rx.emoji || rx[0] || "👍")}</span>`).join("")}</div>` : ""}
      </div>

      ${reviews.length ? `
        <h3 style="margin:14px 0 8px;font-size:13px">Reviews (${reviews.length})</h3>
        ${reviews.map((rv) => {
          const verdict = rv.verdict || "comment";
          const vBadge = verdict === "accept" ? "badge-open" : verdict === "reject" ? "badge-danger" : "badge-muted";
          const rvSummary = Array.isArray(rv.summary)
            ? (rv.summary.length ? (rv.summary[rv.summary.length - 1].body || "") : "")
            : (rv.summary || "");
          const rvComments = (rv.comments && rv.comments.comments) ? Object.entries(rv.comments.comments).filter(([, c]) => c) : [];
          return `<div class="thread-card">
            <div class="thread-header">
              <div><span class="badge ${vBadge}">${RG.esc(String(verdict).toUpperCase())}</span> <strong>${RG.esc(RG.shortId((rv.author && rv.author.id) || rv.author, 18))}</strong></div>
              <span class="muted">${RG.fmtTime(rv.timestamp)}</span>
            </div>
            <div class="thread-body">${RG.esc(rvSummary || "(No review summary)")}</div>
            ${rvComments.length ? `<div class="thread-footer" style="flex-direction:column;align-items:stretch">
              ${rvComments.map(([rcid, rc]) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:4px 0">
                <div><span class="mono muted">${RG.esc(rcid.slice(0, 7))}</span> ${RG.esc((rc.edits && rc.edits.length ? rc.edits[rc.edits.length - 1].body : rc.body) || "")}</div>
                <div style="display:flex;gap:4px">
                  <button class="btn btn-xs" data-resolve="${RG.esc(rv.id)}" data-rcid="${RG.esc(rcid)}" data-un="0">Resolve</button>
                  <button class="btn btn-xs" data-resolve="${RG.esc(rv.id)}" data-rcid="${RG.esc(rcid)}" data-un="1">Unresolve</button>
                </div>
              </div>`).join("")}
            </div>` : ""}
          </div>`;
        }).join("")}
      ` : ""}

      <h3 style="margin:14px 0 8px;font-size:13px">Discussion Comments (${comments.length})</h3>
      ${comments.map((c) => {
        const bodyTxt = (c.edits && c.edits.length ? c.edits[c.edits.length - 1].body : c.body) || "";
        return `<div class="thread-card ${c.replyTo ? "thread-reply" : ""}">
          <div class="thread-header">
            <div><strong>${RG.esc(RG.shortId(c.author, 18))}</strong> <span class="mono muted">#${RG.esc(c.id.slice(0, 7))}</span></div>
            <div style="display:flex;gap:4px;align-items:center">
              <span class="muted">${RG.fmtTime(c.timestamp)}</span>
              <button class="btn btn-xs" data-cm="reply" data-cid="${RG.esc(c.id)}">Reply</button>
              <button class="btn btn-xs" data-cm="edit" data-cid="${RG.esc(c.id)}" data-body="${RG.esc(bodyTxt)}">Edit</button>
              <button class="btn btn-xs" data-cm="react" data-cid="${RG.esc(c.id)}">😀</button>
              <button class="btn btn-xs btn-danger" data-cm="redact" data-cid="${RG.esc(c.id)}">Redact</button>
            </div>
          </div>
          <div class="thread-body">${RG.esc(bodyTxt)}</div>
        </div>`;
      }).join("") || `<p class="muted">No comments on this revision yet.</p>`}

      <div class="card" style="margin-top:14px">
        <div class="form-group">
          <label class="form-label">Add Comment to Revision ${RG.esc((selectedRevisionId || "").slice(0, 7))}</label>
          <textarea class="textarea" id="pc-new-msg" placeholder="Write a comment…"></textarea>
        </div>
        <button class="btn btn-primary btn-sm" id="pc-submit">Post Comment</button>
      </div>
    `;

    bodyEl.querySelector("#pc-submit").onclick = async () => {
      const msg = bodyEl.querySelector("#pc-new-msg").value.trim();
      if (!msg) return RG.toast("Comment cannot be empty", "err");
      await doAction("comment", { mode: "create", message: msg }, "Posted comment");
    };

    bodyEl.querySelectorAll("[data-resolve]").forEach((b) => {
      b.onclick = () => doAction("resolve", {
        review_id: b.dataset.resolve,
        comment_id: b.dataset.rcid,
        unresolve: b.dataset.un === "1",
      }, b.dataset.un === "1" ? "Unresolved review comment" : "Resolved review comment");
    });

    bodyEl.querySelectorAll("[data-cm]").forEach((b) => {
      b.onclick = () => {
        const mode = b.dataset.cm;
        const cid = b.dataset.cid;
        if (mode === "redact") {
          return doAction("comment", { mode: "redact", comment_id: cid }, "Redacted comment");
        }
        if (mode === "react") {
          return RG.openModal({
            title: "React to Comment",
            bodyHtml: `
              <div class="form-group"><label class="form-label">Emoji</label><input class="input" id="cm-em" value="👍" /></div>
              <label class="checkbox-row"><input type="checkbox" id="cm-undo" /> Remove reaction (--undo)</label>
            `,
            buttons: [
              { label: "Cancel" },
              {
                label: "Apply",
                cls: "btn-primary",
                onClick: (m) => doAction("comment", { mode: "react", comment_id: cid, emoji: m.querySelector("#cm-em").value.trim() || "👍", undo: m.querySelector("#cm-undo").checked }, "Updated reaction"),
              },
            ],
          });
        }
        RG.openModal({
          title: mode === "edit" ? "Edit Comment" : "Reply to Comment",
          bodyHtml: `<div class="form-group"><label class="form-label">Message</label><textarea class="textarea" id="cm-txt">${RG.esc(b.dataset.body || "")}</textarea></div>`,
          buttons: [
            { label: "Cancel" },
            {
              label: mode === "edit" ? "Save Edit" : "Post Reply",
              cls: "btn-primary",
              onClick: (m) => doAction("comment", {
                mode,
                comment_id: mode === "edit" ? cid : "",
                reply_to: mode === "reply" ? cid : "",
                message: m.querySelector("#cm-txt").value,
              }, mode === "edit" ? "Edited comment" : "Posted reply"),
            },
          ],
        });
      };
    });
  }

  function openCreatePatchModal(opts = {}) {
    const repoPath = RG.repoPath();
    if (!repoPath) return RG.toast("Select a local working copy first to push a patch", "err");
    const isUpdate = Boolean(opts.patchId);
    RG.openModal({
      title: isUpdate ? `Push New Revision to Patch #${opts.patchId.slice(0, 7)}` : "Open New Radicle Patch (git push rad HEAD:refs/patches)",
      width: "600px",
      bodyHtml: `
        <div class="form-row">
          <div class="form-group"><label class="form-label">Source Ref</label><input class="input mono" id="np-ref" value="${RG.esc(opts.sourceRef || "HEAD")}" /></div>
          <div class="form-group"><label class="form-label">Radicle Remote</label><input class="input mono" id="np-remote" value="rad" /></div>
        </div>
        <div class="form-group"><label class="form-label">${isUpdate ? "Revision Summary (-o patch.message)" : "Patch Title (-o patch.message)"}</label><input class="input" id="np-title" value="${RG.esc(opts.title || "")}" placeholder="Short summary of your changes" /></div>
        <div class="form-group"><label class="form-label">Description (optional)</label><textarea class="textarea" id="np-desc" placeholder="Detailed explanation…">${RG.esc(opts.description || "")}</textarea></div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Base Ref (-o patch.base, optional)</label><input class="input mono" id="np-base" placeholder="Leave empty for canonical default branch" /></div>
          <div class="form-group">
            <label class="form-label">Network Sync Option</label>
            <select class="select" id="np-sync">
              <option value="default">Default</option>
              <option value="sync">Force sync (-o sync)</option>
              <option value="nosync">Skip sync (-o no-sync)</option>
            </select>
          </div>
        </div>
        ${!isUpdate ? `<label class="checkbox-row"><input type="checkbox" id="np-draft" /> Open as Draft (-o patch.draft)</label>` : ""}
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: isUpdate ? "Push Revision" : "Open Patch",
          cls: "btn-primary",
          onClick: async (m) => {
            const syncVal = m.querySelector("#np-sync").value;
            const r = await RG.apiPost("/api/git/push-patch", {
              path: repoPath,
              remote: m.querySelector("#np-remote").value.trim() || "rad",
              source_ref: m.querySelector("#np-ref").value.trim() || "HEAD",
              patch_id: opts.patchId || null,
              title: m.querySelector("#np-title").value,
              description: m.querySelector("#np-desc").value,
              base: m.querySelector("#np-base").value.trim() || null,
              draft: !isUpdate && m.querySelector("#np-draft").checked,
              sync: syncVal === "sync" ? true : syncVal === "nosync" ? false : null,
            });
            if (RG.handleCmdResult(r, isUpdate ? "Pushed new patch revision" : "Opened Radicle patch")) {
              RG.app.refreshAll();
            }
          },
        },
      ],
    });
  }

  return { render, openCreatePatchModal };
})();
