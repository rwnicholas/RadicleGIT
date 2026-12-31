/* GitHub Desktop-style Git Views: Changes, History, Branches/Tags/Remotes */

window.RG = window.RG || {};

RG.views = RG.views || {};

RG.views.git = (function () {
  let selectedFile = null; // {path, staged, untracked}
  let fileFilter = "";
  let selectedCommitSha = null;
  let commitSearch = "";
  let historyAllRefs = false;
  let branchesSubtab = "branches";

  function renderNoRepo(container) {
    container.innerHTML = `
      <div class="empty-state">
        <h3>Welcome to RadicleGIT</h3>
        <p style="max-width:480px">Open an existing local Git or Radicle repository, create a new project, or clone/checkout any repository from the Radicle peer-to-peer network.</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center;margin-top:8px">
          <button class="btn btn-primary" id="empty-add-local">Add Local Repository</button>
          <button class="btn" id="empty-create-repo">Create New Repo (Git + Radicle)</button>
          <button class="btn" id="empty-rad-clone">Clone Radicle RID</button>
          <button class="btn" id="empty-git-clone">Clone Git URL</button>
        </div>
      </div>`;
    container.querySelector("#empty-add-local").onclick = () => RG.app.modalAddLocal();
    container.querySelector("#empty-create-repo").onclick = () => RG.app.modalCreateRepo();
    container.querySelector("#empty-rad-clone").onclick = () => RG.app.modalRadClone();
    container.querySelector("#empty-git-clone").onclick = () => RG.app.modalGitClone();
  }

  // ═══════════════════════════════════════════════════════════════════════
  // 1. CHANGES TAB (GitHub Desktop signature staging, diff, commit, stash)
  // ═══════════════════════════════════════════════════════════════════════

  async function renderChanges(container) {
    const repoPath = RG.repoPath();
    if (!repoPath) return renderNoRepo(container);

    const [status, stashesRes] = await Promise.all([
      RG.apiGet("/api/git/status", { path: repoPath }),
      RG.apiGet("/api/git/stashes", { path: repoPath }),
    ]);

    const files = status.files || [];
    const stashes = stashesRes.stashes || [];
    const op = RG.state.activeRepo && RG.state.activeRepo.operation;
    const lastCommit = RG.state.activeRepo && RG.state.activeRepo.last_commit;
    const gitIdent = (RG.state.activeRepo && RG.state.activeRepo.git_identity) || {};

    // Update badge
    const navBadge = document.getElementById("nav-changes-badge");
    if (navBadge) {
      navBadge.textContent = String(files.length);
      navBadge.classList.toggle("hidden", files.length === 0);
    }

    const filtered = files.filter((f) =>
      !fileFilter || f.path.toLowerCase().includes(fileFilter.toLowerCase())
    );

    if (!selectedFile || !files.some((f) => f.path === selectedFile.path)) {
      selectedFile = files.length
        ? { path: files[0].path, staged: files[0].staged && !files[0].unstaged, untracked: files[0].untracked }
        : null;
    }

    const stagedFiles = files.filter((f) => f.staged);

    container.innerHTML = `
      ${op ? `<div class="conflict-banner">
        <div><strong>In-progress ${RG.esc(op.toUpperCase())}</strong> — resolve any conflicts, stage files, then continue or abort.</div>
        <div style="display:flex;gap:6px">
          <button class="btn btn-sm btn-primary" id="btn-op-continue">Continue ${RG.esc(op)}</button>
          <button class="btn btn-sm btn-danger" id="btn-op-abort">Abort ${RG.esc(op)}</button>
        </div>
      </div>` : ""}
      <div class="split-view">
        <div class="left-pane">
          <div class="pane-header">
            <input class="input" id="changes-filter" placeholder="Filter ${files.length} changed file(s)…" value="${RG.esc(fileFilter)}" style="flex:1" />
          </div>
          <div style="padding:7px 10px;border-bottom:1px solid var(--border);display:flex;flex-direction:column;gap:6px;background:var(--bg-elevated)">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:6px">
              <span class="muted" style="font-size:11.5px">${status.staged_count || 0} staged · ${status.unstaged_count || 0} unstaged</span>
              <button class="btn btn-xs" id="btn-stash-menu">Stash (${stashes.length})</button>
            </div>
            <div style="display:flex;gap:4px;flex-wrap:wrap">
              <button class="btn btn-xs" id="btn-stage-all" ${files.length ? "" : "disabled"}>Stage All</button>
              <button class="btn btn-xs" id="btn-unstage-all" ${status.staged_count ? "" : "disabled"}>Unstage All</button>
              <button class="btn btn-xs btn-danger" id="btn-discard-selected" style="margin-left:auto" ${stagedFiles.length ? "" : "disabled"} title="Discard all checked/staged files back to HEAD">Discard Selected (${stagedFiles.length})</button>
            </div>
          </div>

          <div class="pane-scroll" id="changes-file-list">
            ${filtered.length === 0 ? `<div class="empty-state" style="padding:24px"><p>Working tree clean ✨</p></div>` : ""}
          </div>

          <div class="commit-box">
            <button type="button" id="btn-commit-identity" title="Click to configure separate/anonymous Git identity in Settings" style="display:flex;align-items:center;gap:6px;background:var(--bg-surface);border:1px solid var(--border);border-radius:5px;padding:4px 8px;cursor:pointer;color:var(--text-secondary);font-size:11px;text-align:left;width:100%">
              <span class="badge ${gitIdent.source === "radiclegit" ? "badge-rad" : "badge-muted"}">${gitIdent.source === "radiclegit" ? "RAD ID" : "GIT"}</span>
              <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">
                ${RG.esc(gitIdent.name || "(no name)")} &lt;${RG.esc(gitIdent.email || "no email")}&gt;
              </span>
              <span class="muted">⚙</span>
            </button>
            <input class="input" id="commit-summary" placeholder="Summary (required)" />
            <textarea class="textarea" id="commit-desc" placeholder="Description (optional)" style="min-height:58px"></textarea>
            <div class="commit-options">
              <label class="checkbox-row"><input type="checkbox" id="commit-amend" /> Amend</label>
              <label class="checkbox-row"><input type="checkbox" id="commit-sign" /> Sign (-S)</label>
              <button class="btn btn-primary" id="btn-do-commit" style="flex:1">
                Commit to <strong>${RG.esc((RG.state.activeRepo && RG.state.activeRepo.branch) || "HEAD")}</strong>
              </button>
            </div>
          </div>

          ${lastCommit ? `<div class="undo-bar">
            <div style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">
              <span class="muted">Last:</span> <strong>${RG.esc(lastCommit.subject)}</strong>
              <span class="muted">(${RG.esc(lastCommit.short_sha)})</span>
            </div>
            <button class="btn btn-xs" id="btn-undo-commit" title="Soft reset HEAD~1 keeping changes staged">Undo</button>
          </div>` : ""}
        </div>

        <div class="right-pane">
          <div class="pane-header" id="diff-toolbar">
            <span class="mono" id="diff-active-path">${selectedFile ? RG.esc(selectedFile.path) : "No file selected"}</span>
            <div style="margin-left:auto;display:flex;gap:6px;align-items:center">
              <button class="btn btn-xs ${RG.state.diffMode === "unified" ? "btn-primary" : ""}" id="btn-diff-unified">Unified</button>
              <button class="btn btn-xs ${RG.state.diffMode === "split" ? "btn-primary" : ""}" id="btn-diff-split">Split</button>
              ${selectedFile ? `
                <button class="btn btn-xs" id="btn-toggle-diff-stage">${selectedFile.staged ? "Viewing Staged → Show Unstaged" : "Viewing Unstaged → Show Staged"}</button>
                <button class="btn btn-xs btn-danger" id="btn-discard-file">Discard File</button>
              ` : ""}
            </div>
          </div>
          <div class="pane-scroll" id="changes-diff-container"></div>
        </div>
      </div>
    `;

    // Wire in-progress operation controls
    if (op) {
      const endpoint = op === "merge" ? "/api/git/merge" : op === "rebase" ? "/api/git/rebase" : op === "cherry-pick" ? "/api/git/cherry-pick" : "/api/git/revert";
      container.querySelector("#btn-op-continue").onclick = async () => {
        const res = await RG.apiPost(endpoint, { path: repoPath, continue: true });
        RG.handleCmdResult(res, `Continued ${op}`);
        RG.app.refreshAll();
      };
      container.querySelector("#btn-op-abort").onclick = async () => {
        const res = await RG.apiPost(endpoint, { path: repoPath, abort: true });
        RG.handleCmdResult(res, `Aborted ${op}`);
        RG.app.refreshAll();
      };
    }

    // Filter input
    const filterEl = container.querySelector("#changes-filter");
    filterEl.oninput = () => {
      fileFilter = filterEl.value;
      renderChanges(container);
    };

    // Populate file rows
    const listEl = container.querySelector("#changes-file-list");
    for (const f of filtered) {
      const row = document.createElement("div");
      const isSel = selectedFile && selectedFile.path === f.path;
      row.className = `file-row ${isSel ? "selected" : ""}`;
      const parts = f.path.split("/");
      const base = parts.pop();
      const dir = parts.length ? parts.join("/") + "/" : "";
      row.innerHTML = `
        <input type="checkbox" ${f.staged ? "checked" : ""} title="${f.staged ? "Staged (click to unstage)" : "Unstaged (click to stage)"}" />
        <div class="file-name" title="${RG.esc(f.path)}">
          ${dir ? `<span class="file-dir">${RG.esc(dir)}</span>` : ""}<span>${RG.esc(base)}</span>
          ${f.staged && f.unstaged ? `<span class="badge badge-warn" style="margin-left:4px">partial</span>` : ""}
        </div>
        <span class="file-status-tag st-${RG.esc(f.status)}">${RG.esc(f.status)}</span>
      `;
      const cb = row.querySelector("input[type=checkbox]");
      cb.onclick = async (e) => {
        e.stopPropagation();
        if (cb.checked) {
          await RG.apiPost("/api/git/stage", { path: repoPath, files: [f.path] });
        } else {
          await RG.apiPost("/api/git/unstage", { path: repoPath, files: [f.path] });
        }
        renderChanges(container);
      };
      row.onclick = () => {
        selectedFile = { path: f.path, staged: f.staged && !f.unstaged, untracked: f.untracked };
        renderChanges(container);
      };
      listEl.appendChild(row);
    }

    // Stage/Unstage all
    container.querySelector("#btn-stage-all").onclick = async () => {
      await RG.apiPost("/api/git/stage", { path: repoPath, all: true });
      renderChanges(container);
    };
    container.querySelector("#btn-unstage-all").onclick = async () => {
      await RG.apiPost("/api/git/unstage", { path: repoPath, all: true });
      renderChanges(container);
    };
    container.querySelector("#btn-discard-selected").onclick = () => {
      if (!stagedFiles.length) return;
      const paths = stagedFiles.map((f) => f.path);
      RG.openModal({
        title: `Discard ${stagedFiles.length} Selected File${stagedFiles.length === 1 ? "" : "s"}?`,
        bodyHtml: `
          <p>This will permanently revert all staged and unstaged changes in the selected file(s) back to <code>HEAD</code> (and delete newly added files). This cannot be undone.</p>
          <div class="code-block" style="max-height:220px;margin-top:8px">${stagedFiles.map((f) => `${RG.esc(f.status)}  ${RG.esc(f.path)}`).join("\n")}</div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: `Discard ${stagedFiles.length} File${stagedFiles.length === 1 ? "" : "s"}`,
            cls: "btn-danger",
            onClick: async () => {
              const res = await RG.apiPost("/api/git/discard", { path: repoPath, files: paths, untracked: false });
              if (RG.handleCmdResult(res, `Discarded ${stagedFiles.length} file(s)`)) {
                if (selectedFile && paths.includes(selectedFile.path)) selectedFile = null;
                await RG.app.refreshAll();
              }
            },
          },
        ],
      });
    };

    // Stash modal
    container.querySelector("#btn-stash-menu").onclick = () => openStashModal(repoPath, stashes, () => renderChanges(container));
    container.querySelector("#btn-commit-identity").onclick = () => RG.app.switchTab("settings");

    // Commit
    container.querySelector("#btn-do-commit").onclick = async () => {
      const summary = container.querySelector("#commit-summary").value.trim();
      const description = container.querySelector("#commit-desc").value;
      const amend = container.querySelector("#commit-amend").checked;
      const sign = container.querySelector("#commit-sign").checked;
      if (!summary) return RG.toast("Commit summary is required", "err");

      // Auto-stage all if nothing is staged (GitHub Desktop convenience!)
      if ((status.staged_count || 0) === 0 && files.length > 0 && !amend) {
        await RG.apiPost("/api/git/stage", { path: repoPath, all: true });
      }
      const res = await RG.apiPost("/api/git/commit", { path: repoPath, summary, description, amend, sign });
      if (RG.handleCmdResult(res, "Committed changes")) {
        await RG.app.refreshAll();
      }
    };

    if (lastCommit) {
      container.querySelector("#btn-undo-commit").onclick = async () => {
        const res = await RG.apiPost("/api/git/undo-commit", { path: repoPath });
        if (RG.handleCmdResult(res, "Undid last commit (changes preserved in index)")) {
          await RG.app.refreshAll();
        }
      };
    }

    // Diff mode toggles
    container.querySelector("#btn-diff-unified").onclick = () => {
      RG.state.diffMode = "unified";
      RG.apiPost("/api/preferences", { diff_mode: "unified" });
      renderChanges(container);
    };
    container.querySelector("#btn-diff-split").onclick = () => {
      RG.state.diffMode = "split";
      RG.apiPost("/api/preferences", { diff_mode: "split" });
      renderChanges(container);
    };

    if (selectedFile) {
      container.querySelector("#btn-toggle-diff-stage").onclick = () => {
        selectedFile.staged = !selectedFile.staged;
        renderChanges(container);
      };
      container.querySelector("#btn-discard-file").onclick = () => {
        RG.openModal({
          title: "Discard File Changes",
          bodyHtml: `<p>Discard all local changes to <code>${RG.esc(selectedFile.path)}</code>? This cannot be undone.</p>`,
          buttons: [
            { label: "Cancel" },
            {
              label: "Discard",
              cls: "btn-danger",
              onClick: async () => {
                const res = await RG.apiPost("/api/git/discard", {
                  path: repoPath,
                  files: [selectedFile.path],
                  untracked: selectedFile.untracked,
                });
                RG.handleCmdResult(res, "Discarded file changes");
                selectedFile = null;
                renderChanges(container);
              },
            },
          ],
        });
      };

      const diffRes = await RG.apiGet("/api/git/diff", {
        path: repoPath,
        file: selectedFile.path,
        staged: selectedFile.staged ? "1" : "0",
        untracked: selectedFile.untracked ? "1" : "0",
      });
      const diffEl = container.querySelector("#changes-diff-container");
      if (diffRes.binary) {
        diffEl.innerHTML = `<div class="empty-state"><p>Binary file (${RG.esc(selectedFile.path)})</p></div>`;
      } else {
        RG.diff.render(diffEl, diffRes.diff || "", {
          mode: RG.state.diffMode,
          staged: selectedFile.staged,
          emptyText: selectedFile.staged ? "No staged changes in this file." : "No unstaged changes in this file.",
          onStageHunk: !selectedFile.untracked
            ? async (patch) => {
                const r = await RG.apiPost("/api/git/apply-patch", { path: repoPath, patch, cached: true, reverse: false });
                if (RG.handleCmdResult(r, "Staged hunk")) renderChanges(container);
              }
            : null,
          onUnstageHunk: async (patch) => {
            const r = await RG.apiPost("/api/git/apply-patch", { path: repoPath, patch, cached: true, reverse: true });
            if (RG.handleCmdResult(r, "Unstaged hunk")) renderChanges(container);
          },
          onDiscardHunk: !selectedFile.untracked
            ? async (patch) => {
                const r = await RG.apiPost("/api/git/apply-patch", { path: repoPath, patch, cached: false, reverse: true });
                if (RG.handleCmdResult(r, "Discarded hunk")) renderChanges(container);
              }
            : null,
        });
      }
    } else {
      container.querySelector("#changes-diff-container").innerHTML = `
        <div class="empty-state">
          <h3>No Local Changes</h3>
          <p>Modify files in <code>${RG.esc(repoPath)}</code> to stage hunks, commit, or push a Radicle patch.</p>
          ${RG.currentRid() ? `<button class="btn btn-primary" id="btn-clean-open-patch">Open Radicle Patch from HEAD</button>` : ""}
        </div>`;
      const btnP = container.querySelector("#btn-clean-open-patch");
      if (btnP) btnP.onclick = () => RG.views.patches.openCreatePatchModal();
    }
  }

  function openStashModal(repoPath, stashes, onDone) {
    RG.openModal({
      title: "Git Stashes",
      width: "640px",
      bodyHtml: `
        <div class="form-group">
          <label class="form-label">Save Current Changes to Stash</label>
          <div class="input-group">
            <input class="input" id="stash-msg" placeholder="Optional stash message…" />
            <button class="btn btn-primary" id="btn-stash-save" type="button">Stash Push</button>
          </div>
          <label class="checkbox-row" style="margin-top:6px"><input type="checkbox" id="stash-untracked" checked /> Include untracked files (-u)</label>
        </div>
        <hr style="border:none;border-top:1px solid var(--border);margin:14px 0" />
        <div class="form-label">Saved Stashes (${stashes.length})</div>
        ${stashes.length === 0 ? `<p class="muted">No stashes saved.</p>` : `
          <table class="data-table">
            <thead><tr><th>Ref</th><th>Message</th><th>Age</th><th>Actions</th></tr></thead>
            <tbody>
              ${stashes.map((s) => `<tr>
                <td class="mono">${RG.esc(s.ref)}</td>
                <td>${RG.esc(s.message)}</td>
                <td class="muted">${RG.esc(s.date)}</td>
                <td style="white-space:nowrap">
                  <button class="btn btn-xs" data-st="apply" data-ref="${RG.esc(s.ref)}">Apply</button>
                  <button class="btn btn-xs btn-primary" data-st="pop" data-ref="${RG.esc(s.ref)}">Pop</button>
                  <button class="btn btn-xs btn-danger" data-st="drop" data-ref="${RG.esc(s.ref)}">Drop</button>
                </td>
              </tr>`).join("")}
            </tbody>
          </table>`}
      `,
      buttons: [{ label: "Close" }],
      onMount: (el) => {
        el.querySelector("#btn-stash-save").onclick = async () => {
          const msg = el.querySelector("#stash-msg").value;
          const untracked = el.querySelector("#stash-untracked").checked;
          const res = await RG.apiPost("/api/git/stash/push", { path: repoPath, message: msg, include_untracked: untracked });
          if (RG.handleCmdResult(res, "Saved stash")) {
            RG.closeModal();
            onDone();
          }
        };
        el.querySelectorAll("[data-st]").forEach((b) => {
          b.onclick = async () => {
            const res = await RG.apiPost("/api/git/stash/action", { path: repoPath, action: b.dataset.st, ref: b.dataset.ref });
            if (RG.handleCmdResult(res, `Stash ${b.dataset.st} succeeded`)) {
              RG.closeModal();
              onDone();
            }
          };
        });
      },
    });
  }

  // ═══════════════════════════════════════════════════════════════════════
  // 2. HISTORY TAB (Commit list, search, commit detail & diff + actions)
  // ═══════════════════════════════════════════════════════════════════════

  async function renderHistory(container) {
    const repoPath = RG.repoPath();
    if (!repoPath) return renderNoRepo(container);

    const hist = await RG.apiGet("/api/git/history", {
      path: repoPath,
      limit: 150,
      search: commitSearch,
      all: historyAllRefs ? "1" : "0",
    });
    const commits = hist.commits || [];
    if (!selectedCommitSha || !commits.some((c) => c.sha === selectedCommitSha)) {
      selectedCommitSha = commits.length ? commits[0].sha : null;
    }

    container.innerHTML = `
      <div class="split-view">
        <div class="left-pane left-pane-wide">
          <div class="pane-header">
            <input class="input" id="hist-search" placeholder="Search commits…" value="${RG.esc(commitSearch)}" style="flex:1" />
            <label class="checkbox-row"><input type="checkbox" id="hist-all" ${historyAllRefs ? "checked" : ""} /> All refs</label>
          </div>
          <div class="pane-scroll" id="hist-list">
            ${commits.length === 0 ? `<div class="empty-state"><p>No commits found.</p></div>` : ""}
          </div>
        </div>
        <div class="right-pane" id="hist-detail">
          <div class="loading-state">Select a commit…</div>
        </div>
      </div>
    `;

    const searchEl = container.querySelector("#hist-search");
    searchEl.onkeydown = (e) => {
      if (e.key === "Enter") {
        commitSearch = searchEl.value;
        renderHistory(container);
      }
    };
    container.querySelector("#hist-all").onchange = (e) => {
      historyAllRefs = e.target.checked;
      renderHistory(container);
    };

    const listEl = container.querySelector("#hist-list");
    for (const c of commits) {
      const row = document.createElement("div");
      row.className = `commit-row ${c.sha === selectedCommitSha ? "selected" : ""}`;
      const refBadges = (c.refs || []).map((r) => `<span class="badge badge-accent">${RG.esc(r)}</span>`).join(" ");
      const sigBadge = c.sig_status === "G" ? `<span class="badge badge-success" title="Valid signature">✓ signed</span>` : "";
      row.innerHTML = `
        <div class="commit-subject">${RG.esc(c.subject)}</div>
        <div class="commit-meta">
          <span class="mono">${RG.esc(c.short_sha)}</span>
          <span>${RG.esc(c.author_name)}</span>
          <span>· ${RG.esc(c.relative_date)}</span>
          ${sigBadge}
          ${refBadges}
        </div>
      `;
      row.onclick = () => {
        selectedCommitSha = c.sha;
        renderHistory(container);
      };
      listEl.appendChild(row);
    }

    if (selectedCommitSha) {
      await loadCommitDetail(container.querySelector("#hist-detail"), repoPath, selectedCommitSha);
    }
  }

  async function loadCommitDetail(el, repoPath, sha) {
    const [detail, diffRes] = await Promise.all([
      RG.apiGet("/api/git/commit", { path: repoPath, sha }),
      RG.apiGet("/api/git/commit/diff", { path: repoPath, sha }),
    ]);
    if (!detail.ok) {
      el.innerHTML = `<div class="empty-state"><p>${RG.esc(detail.error || "Unable to load commit")}</p></div>`;
      return;
    }

    el.innerHTML = `
      <div class="pane-header" style="flex-direction:column;align-items:stretch;gap:8px">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px">
          <div>
            <h2 style="font-size:15px">${RG.esc(detail.subject)}</h2>
            ${detail.body ? `<pre class="muted" style="margin:6px 0 0;white-space:pre-wrap;font-family:inherit">${RG.esc(detail.body)}</pre>` : ""}
          </div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end">
            <button class="btn btn-xs" id="btn-c-copy">Copy SHA</button>
            <button class="btn btn-xs" id="btn-c-branch">Branch Here</button>
            <button class="btn btn-xs" id="btn-c-tag">Tag</button>
            <button class="btn btn-xs" id="btn-c-cherry">Cherry-Pick</button>
            <button class="btn btn-xs" id="btn-c-revert">Revert</button>
            <button class="btn btn-xs" id="btn-c-checkout">Checkout</button>
            ${RG.currentRid() ? `<button class="btn btn-xs btn-primary" id="btn-c-patch">Push as Patch</button>` : ""}
          </div>
        </div>
        <div class="commit-meta">
          <span class="mono">${RG.esc(detail.sha)}</span>
          <span>Author: <strong>${RG.esc(detail.author_name)}</strong> &lt;${RG.esc(detail.author_email)}&gt;</span>
          <span>${RG.esc(detail.relative_date)}</span>
          ${detail.sig_signer ? `<span class="badge badge-success">Signed by ${RG.esc(detail.sig_signer)}</span>` : ""}
          <span>· ${detail.files.length} changed file(s)</span>
        </div>
      </div>
      <div class="pane-scroll" id="commit-diff-scroll"></div>
    `;

    el.querySelector("#btn-c-copy").onclick = () => RG.copyText(detail.sha, "Copied commit SHA");
    el.querySelector("#btn-c-checkout").onclick = async () => {
      const r = await RG.apiPost("/api/git/checkout", { path: repoPath, ref: detail.sha });
      if (RG.handleCmdResult(r, `Checked out ${detail.short_sha}`)) RG.app.refreshAll();
    };
    el.querySelector("#btn-c-cherry").onclick = async () => {
      const r = await RG.apiPost("/api/git/cherry-pick", { path: repoPath, sha: detail.sha });
      if (RG.handleCmdResult(r, `Cherry-picked ${detail.short_sha}`)) RG.app.refreshAll();
    };
    el.querySelector("#btn-c-revert").onclick = async () => {
      const r = await RG.apiPost("/api/git/revert", { path: repoPath, sha: detail.sha });
      if (RG.handleCmdResult(r, `Reverted ${detail.short_sha}`)) RG.app.refreshAll();
    };
    el.querySelector("#btn-c-branch").onclick = () => {
      RG.openModal({
        title: `Create Branch from ${detail.short_sha}`,
        bodyHtml: `<div class="form-group"><label class="form-label">Branch Name</label><input class="input" id="new-br-name" placeholder="feature/my-branch" /></div>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Create & Checkout",
            cls: "btn-primary",
            onClick: async (m) => {
              const name = m.querySelector("#new-br-name").value.trim();
              if (!name) return false;
              const r = await RG.apiPost("/api/git/branch/create", { path: repoPath, name, start_point: detail.sha, checkout: true });
              if (RG.handleCmdResult(r, `Created branch ${name}`)) RG.app.refreshAll();
            },
          },
        ],
      });
    };
    el.querySelector("#btn-c-tag").onclick = () => {
      RG.openModal({
        title: `Create Tag on ${detail.short_sha}`,
        bodyHtml: `
          <div class="form-group"><label class="form-label">Tag Name</label><input class="input" id="new-tag-name" placeholder="v1.0.0" /></div>
          <div class="form-group"><label class="form-label">Annotation Message (optional)</label><textarea class="textarea" id="new-tag-msg"></textarea></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Create Tag",
            cls: "btn-primary",
            onClick: async (m) => {
              const name = m.querySelector("#new-tag-name").value.trim();
              const message = m.querySelector("#new-tag-msg").value.trim() || null;
              if (!name) return false;
              const r = await RG.apiPost("/api/git/tag/create", { path: repoPath, name, target: detail.sha, message });
              if (RG.handleCmdResult(r, `Created tag ${name}`)) RG.app.refreshAll();
            },
          },
        ],
      });
    };
    const btnPatch = el.querySelector("#btn-c-patch");
    if (btnPatch) {
      btnPatch.onclick = () => RG.views.patches.openCreatePatchModal({ sourceRef: detail.sha, title: detail.subject });
    }

    RG.diff.render(el.querySelector("#commit-diff-scroll"), diffRes.diff || "", { mode: RG.state.diffMode });
  }

  // ═══════════════════════════════════════════════════════════════════════
  // 3. BRANCHES, TAGS & REMOTES (Git + `rad remote` unified!)
  // ═══════════════════════════════════════════════════════════════════════

  async function renderBranches(container) {
    const repoPath = RG.repoPath();
    if (!repoPath) return renderNoRepo(container);

    const hasRad = Boolean(RG.currentRid());
    const [brRes, tagRes, remRes, radRemRes] = await Promise.all([
      RG.apiGet("/api/git/branches", { path: repoPath }),
      RG.apiGet("/api/git/tags", { path: repoPath }),
      RG.apiGet("/api/git/remotes", { path: repoPath }),
      hasRad ? RG.apiGet("/api/rad/remote/list", { path: repoPath, mode: "all" }) : Promise.resolve({ ok: false, raw: "" }),
    ]);

    container.innerHTML = `
      <div class="subtabs">
        <button class="subtab ${branchesSubtab === "branches" ? "active" : ""}" data-st="branches">Branches (${(brRes.local || []).length} local / ${(brRes.remote || []).length} remote)</button>
        <button class="subtab ${branchesSubtab === "tags" ? "active" : ""}" data-st="tags">Tags (${(tagRes.tags || []).length})</button>
        <button class="subtab ${branchesSubtab === "remotes" ? "active" : ""}" data-st="remotes">Git &amp; Radicle Remotes (${(remRes.remotes || []).length})</button>
      </div>
      <div class="page-scroll" id="br-content"></div>
    `;

    container.querySelectorAll(".subtab").forEach((t) => {
      t.onclick = () => {
        branchesSubtab = t.dataset.st;
        renderBranches(container);
      };
    });

    const content = container.querySelector("#br-content");

    if (branchesSubtab === "branches") {
      content.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Local Branches</h3>
            <button class="btn btn-primary btn-sm" id="btn-new-branch">+ New Branch</button>
          </div>
          <table class="data-table">
            <thead><tr><th>Branch</th><th>Commit</th><th>Upstream</th><th>Updated</th><th>Actions</th></tr></thead>
            <tbody>
              ${(brRes.local || []).map((b) => `<tr>
                <td>
                  ${b.current ? `<span class="badge badge-open">HEAD</span> ` : ""}
                  <strong>${RG.esc(b.name)}</strong>
                </td>
                <td class="mono">${RG.esc(b.sha)} <span class="muted">${RG.esc(b.subject.slice(0, 48))}</span></td>
                <td class="mono muted">${RG.esc(b.upstream || "—")} ${RG.esc(b.track)}</td>
                <td class="muted">${RG.esc(b.date)}</td>
                <td style="white-space:nowrap">
                  ${!b.current ? `<button class="btn btn-xs btn-primary" data-ba="checkout" data-n="${RG.esc(b.name)}">Checkout</button>` : ""}
                  ${!b.current ? `<button class="btn btn-xs" data-ba="merge" data-n="${RG.esc(b.name)}">Merge into HEAD</button>` : ""}
                  ${!b.current ? `<button class="btn btn-xs" data-ba="rebase" data-n="${RG.esc(b.name)}">Rebase onto</button>` : ""}
                  <button class="btn btn-xs" data-ba="rename" data-n="${RG.esc(b.name)}">Rename</button>
                  ${!b.current ? `<button class="btn btn-xs btn-danger" data-ba="delete" data-n="${RG.esc(b.name)}">Delete</button>` : ""}
                </td>
              </tr>`).join("")}
            </tbody>
          </table>
        </div>

        <div class="card">
          <div class="card-header"><h3 class="card-title">Remote &amp; Radicle Peer Branches</h3></div>
          <table class="data-table">
            <thead><tr><th>Remote Ref</th><th>Commit</th><th>Updated</th><th>Actions</th></tr></thead>
            <tbody>
              ${(brRes.remote || []).map((b) => `<tr>
                <td class="mono">${RG.esc(b.name)}</td>
                <td class="mono">${RG.esc(b.sha)} <span class="muted">${RG.esc(b.subject.slice(0, 52))}</span></td>
                <td class="muted">${RG.esc(b.date)}</td>
                <td style="white-space:nowrap">
                  <button class="btn btn-xs" data-ba="checkout-remote" data-n="${RG.esc(b.name)}">Checkout</button>
                  <button class="btn btn-xs" data-ba="merge" data-n="${RG.esc(b.name)}">Merge</button>
                  <button class="btn btn-xs" data-ba="rebase" data-n="${RG.esc(b.name)}">Rebase onto</button>
                </td>
              </tr>`).join("") || `<tr><td colspan="4" class="muted">No remote tracking branches.</td></tr>`}
            </tbody>
          </table>
        </div>
      `;

      content.querySelector("#btn-new-branch").onclick = () => RG.app.modalCreateBranch();
      content.querySelectorAll("[data-ba]").forEach((btn) => {
        btn.onclick = async () => {
          const act = btn.dataset.ba;
          const name = btn.dataset.n;
          if (act === "checkout" || act === "checkout-remote") {
            const r = await RG.apiPost("/api/git/checkout", { path: repoPath, ref: name });
            if (RG.handleCmdResult(r, `Switched to ${name}`)) RG.app.refreshAll();
          } else if (act === "merge") {
            const r = await RG.apiPost("/api/git/merge", { path: repoPath, ref: name });
            RG.handleCmdResult(r, `Merged ${name}`);
            RG.app.refreshAll();
          } else if (act === "rebase") {
            const r = await RG.apiPost("/api/git/rebase", { path: repoPath, onto: name });
            RG.handleCmdResult(r, `Rebased onto ${name}`);
            RG.app.refreshAll();
          } else if (act === "delete") {
            const r = await RG.apiPost("/api/git/branch/delete", { path: repoPath, name, force: false });
            if (r.ok) {
              RG.toast(`Deleted branch ${name}`, "ok");
              RG.app.refreshAll();
            } else {
              RG.openModal({
                title: `Force Delete Branch ${name}?`,
                bodyHtml: `<pre class="code-block">${RG.esc(r.stderr || r.stdout)}</pre>`,
                buttons: [
                  { label: "Cancel" },
                  {
                    label: "Force Delete (-D)",
                    cls: "btn-danger",
                    onClick: async () => {
                      const fr = await RG.apiPost("/api/git/branch/delete", { path: repoPath, name, force: true });
                      if (RG.handleCmdResult(fr, `Force deleted ${name}`)) RG.app.refreshAll();
                    },
                  },
                ],
              });
            }
          } else if (act === "rename") {
            RG.openModal({
              title: `Rename Branch ${name}`,
              bodyHtml: `<div class="form-group"><label class="form-label">New Name</label><input class="input" id="ren-br" value="${RG.esc(name)}" /></div>`,
              buttons: [
                { label: "Cancel" },
                {
                  label: "Rename",
                  cls: "btn-primary",
                  onClick: async (m) => {
                    const nn = m.querySelector("#ren-br").value.trim();
                    if (!nn) return false;
                    const r = await RG.apiPost("/api/git/branch/rename", { path: repoPath, old_name: name, new_name: nn });
                    if (RG.handleCmdResult(r, `Renamed to ${nn}`)) RG.app.refreshAll();
                  },
                },
              ],
            });
          }
        };
      });
    } else if (branchesSubtab === "tags") {
      content.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Git Tags</h3>
            <button class="btn btn-primary btn-sm" id="btn-create-tag">+ Create Tag</button>
          </div>
          <table class="data-table">
            <thead><tr><th>Tag</th><th>Commit</th><th>Created</th><th>Subject</th><th>Actions</th></tr></thead>
            <tbody>
              ${(tagRes.tags || []).map((t) => `<tr>
                <td class="mono"><strong>${RG.esc(t.name)}</strong></td>
                <td class="mono">${RG.esc(t.sha)}</td>
                <td class="muted">${RG.esc(t.date)}</td>
                <td>${RG.esc(t.subject)}</td>
                <td>
                  <button class="btn btn-xs" data-ta="checkout" data-n="${RG.esc(t.name)}">Checkout</button>
                  <button class="btn btn-xs btn-danger" data-ta="delete" data-n="${RG.esc(t.name)}">Delete</button>
                </td>
              </tr>`).join("") || `<tr><td colspan="5" class="muted">No tags yet.</td></tr>`}
            </tbody>
          </table>
        </div>`;
      content.querySelector("#btn-create-tag").onclick = () => {
        RG.openModal({
          title: "Create Git Tag",
          bodyHtml: `
            <div class="form-group"><label class="form-label">Tag Name</label><input class="input" id="t-name" placeholder="v1.0.0" /></div>
            <div class="form-group"><label class="form-label">Target Ref</label><input class="input" id="t-target" value="HEAD" /></div>
            <div class="form-group"><label class="form-label">Message (annotated tag, optional)</label><textarea class="textarea" id="t-msg"></textarea></div>
          `,
          buttons: [
            { label: "Cancel" },
            {
              label: "Create",
              cls: "btn-primary",
              onClick: async (m) => {
                const r = await RG.apiPost("/api/git/tag/create", {
                  path: repoPath,
                  name: m.querySelector("#t-name").value.trim(),
                  target: m.querySelector("#t-target").value.trim() || "HEAD",
                  message: m.querySelector("#t-msg").value.trim() || null,
                });
                if (RG.handleCmdResult(r, "Created tag")) renderBranches(container);
              },
            },
          ],
        });
      };
      content.querySelectorAll("[data-ta]").forEach((b) => {
        b.onclick = async () => {
          if (b.dataset.ta === "checkout") {
            const r = await RG.apiPost("/api/git/checkout", { path: repoPath, ref: b.dataset.n });
            if (RG.handleCmdResult(r, `Checked out tag ${b.dataset.n}`)) RG.app.refreshAll();
          } else {
            const r = await RG.apiPost("/api/git/tag/delete", { path: repoPath, name: b.dataset.n });
            if (RG.handleCmdResult(r, `Deleted tag ${b.dataset.n}`)) renderBranches(container);
          }
        };
      });
    } else {
      content.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Git Remotes (Standard Git + Radicle)</h3>
            <button class="btn btn-primary btn-sm" id="btn-add-git-remote">+ Add Git Remote</button>
          </div>
          <table class="data-table">
            <thead><tr><th>Name</th><th>Type</th><th>Fetch URL</th><th>Push URL</th><th>Actions</th></tr></thead>
            <tbody>
              ${(remRes.remotes || []).map((r) => `<tr>
                <td class="mono"><strong>${RG.esc(r.name)}</strong></td>
                <td>${r.is_rad ? `<span class="badge badge-rad">Radicle</span>` : `<span class="badge badge-muted">Git</span>`}</td>
                <td class="mono">${RG.esc(r.fetch_url)}</td>
                <td class="mono">${RG.esc(r.push_url)}</td>
                <td style="white-space:nowrap">
                  <button class="btn btn-xs" data-gr="fetch" data-n="${RG.esc(r.name)}">Fetch</button>
                  <button class="btn btn-xs btn-danger" data-gr="rm" data-n="${RG.esc(r.name)}">Remove</button>
                </td>
              </tr>`).join("") || `<tr><td colspan="5" class="muted">No Git remotes configured.</td></tr>`}
            </tbody>
          </table>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Radicle Peer Remotes (<code>rad remote</code>)</h3>
            <div style="display:flex;gap:6px">
              <button class="btn btn-sm" id="btn-rad-rem-tracked">Tracked</button>
              <button class="btn btn-sm" id="btn-rad-rem-untracked">Untracked</button>
              <button class="btn btn-sm btn-primary" id="btn-rad-rem-add" ${hasRad ? "" : "disabled"}>+ Add Peer Remote (rad remote add)</button>
            </div>
          </div>
          ${hasRad ? `<pre class="code-block" id="rad-rem-output">${RG.esc(radRemRes.raw || "No peer remotes found.")}</pre>` : `<p class="muted">Initialize this repository on Radicle (<code>rad init</code>) to manage peer remotes.</p>`}
        </div>
      `;

      content.querySelector("#btn-add-git-remote").onclick = () => {
        RG.openModal({
          title: "Add Git Remote",
          bodyHtml: `
            <div class="form-group"><label class="form-label">Remote Name</label><input class="input" id="gr-name" placeholder="origin" /></div>
            <div class="form-group"><label class="form-label">URL</label><input class="input" id="gr-url" placeholder="https://github.com/user/repo.git or ssh://..." /></div>
          `,
          buttons: [
            { label: "Cancel" },
            {
              label: "Add Remote",
              cls: "btn-primary",
              onClick: async (m) => {
                const r = await RG.apiPost("/api/git/remote/add", {
                  path: repoPath,
                  name: m.querySelector("#gr-name").value.trim(),
                  url: m.querySelector("#gr-url").value.trim(),
                });
                if (RG.handleCmdResult(r, "Added Git remote")) RG.app.refreshAll();
              },
            },
          ],
        });
      };

      content.querySelectorAll("[data-gr]").forEach((b) => {
        b.onclick = async () => {
          if (b.dataset.gr === "fetch") {
            const r = await RG.apiPost("/api/git/fetch", { path: repoPath, remote: b.dataset.n });
            RG.handleCmdResult(r, `Fetched ${b.dataset.n}`);
          } else {
            const r = await RG.apiPost("/api/git/remote/remove", { path: repoPath, name: b.dataset.n });
            if (RG.handleCmdResult(r, `Removed remote ${b.dataset.n}`)) RG.app.refreshAll();
          }
        };
      });

      if (hasRad) {
        content.querySelector("#btn-rad-rem-tracked").onclick = async () => {
          const r = await RG.apiGet("/api/rad/remote/list", { path: repoPath, mode: "tracked" });
          content.querySelector("#rad-rem-output").textContent = r.raw || "(empty)";
        };
        content.querySelector("#btn-rad-rem-untracked").onclick = async () => {
          const r = await RG.apiGet("/api/rad/remote/list", { path: repoPath, mode: "untracked" });
          content.querySelector("#rad-rem-output").textContent = r.raw || "(empty)";
        };
        content.querySelector("#btn-rad-rem-add").onclick = () => {
          RG.openModal({
            title: "Add Radicle Peer Remote (rad remote add)",
            bodyHtml: `
              <div class="form-group"><label class="form-label">Peer DID or Node ID (NID)</label><input class="input mono" id="rr-nid" placeholder="z6Mk… or did:key:z6Mk…" /></div>
              <div class="form-group"><label class="form-label">Custom Git Remote Name (optional)</label><input class="input" id="rr-name" placeholder="Defaults to <alias>@<nid>" /></div>
              <div class="form-row">
                <label class="checkbox-row"><input type="checkbox" id="rr-fetch" checked /> Fetch from local storage (--fetch)</label>
                <label class="checkbox-row"><input type="checkbox" id="rr-sync" checked /> Sync from network (--sync)</label>
              </div>
            `,
            buttons: [
              { label: "Cancel" },
              {
                label: "Add Peer Remote",
                cls: "btn-primary",
                onClick: async (m) => {
                  const r = await RG.apiPost("/api/rad/remote/add", {
                    path: repoPath,
                    nid: m.querySelector("#rr-nid").value.trim(),
                    name: m.querySelector("#rr-name").value.trim() || null,
                    fetch: m.querySelector("#rr-fetch").checked,
                    sync: m.querySelector("#rr-sync").checked,
                  });
                  if (RG.handleCmdResult(r, "Added Radicle peer remote")) renderBranches(container);
                },
              },
            ],
          });
        };
      }
    }
  }

  return { renderChanges, renderHistory, renderBranches };
})();
