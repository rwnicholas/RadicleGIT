/* Complete Radicle Issues workspace (all 11 `rad issue` commands) */

window.RG = window.RG || {};
RG.views = RG.views || {};

RG.views.issues = (function () {
  let stateFilter = "all";
  let assignedFilter = "";
  let searchText = "";
  let selectedIssueId = null;

  async function render(container) {
    const rid = RG.currentRid();
    const repoPath = RG.repoPath();
    if (!rid) {
      container.innerHTML = `
        <div class="empty-state">
          <h3>Not a Radicle Repository</h3>
          <p>Select a Radicle repository or run <code>rad init</code> to manage peer-to-peer Issues.</p>
          ${repoPath ? `<button class="btn btn-primary" id="iss-init-rad">Initialize on Radicle</button>` : ""}
        </div>`;
      const btn = container.querySelector("#iss-init-rad");
      if (btn) btn.onclick = () => RG.app.modalRadInit();
      return;
    }

    const res = await RG.apiGet("/api/rad/issues", {
      rid,
      path: repoPath,
      state: stateFilter,
      assigned: assignedFilter,
    });

    const issues = (res.issues || []).filter(
      (i) => !searchText || i.title.toLowerCase().includes(searchText.toLowerCase()) || i.id.includes(searchText)
    );

    const openCount = (res.issues || []).filter((i) => i.state === "open").length;
    const badge = document.getElementById("nav-issues-badge");
    if (badge) {
      badge.textContent = String(openCount);
      badge.classList.toggle("hidden", openCount === 0);
    }

    if (!selectedIssueId || !issues.some((i) => i.id === selectedIssueId)) {
      selectedIssueId = issues.length ? issues[0].id : null;
    }

    container.innerHTML = `
      <div class="split-view">
        <div class="left-pane left-pane-wide">
          <div class="pane-header">
            <h2 style="flex:1">Issues</h2>
            <button class="btn btn-xs" id="btn-issue-cache" title="rad issue cache">Re-cache</button>
            <button class="btn btn-sm btn-primary" id="btn-open-issue">+ Open Issue</button>
          </div>
          <div style="padding:8px 10px;border-bottom:1px solid var(--border);display:flex;flex-direction:column;gap:6px;background:var(--bg-elevated)">
            <input class="input" id="iss-search" placeholder="Filter issues…" value="${RG.esc(searchText)}" />
            <div style="display:flex;gap:4px;flex-wrap:wrap;align-items:center">
              ${["all", "open", "closed", "solved"].map((st) => `
                <button class="btn btn-xs ${stateFilter === st ? "btn-primary" : ""}" data-ist="${st}">${st}</button>
              `).join("")}
              <label class="checkbox-row" style="margin-left:auto"><input type="checkbox" id="iss-mine" ${assignedFilter === "me" ? "checked" : ""} /> Assigned to me</label>
            </div>
          </div>
          <div class="pane-scroll" id="issue-list">
            ${issues.length === 0 ? `<div class="empty-state" style="padding:24px"><p>No issues found.</p></div>` : ""}
          </div>
        </div>
        <div class="right-pane" id="issue-detail">
          <div class="empty-state"><p>Select an issue or open a new one.</p></div>
        </div>
      </div>
    `;

    container.querySelector("#btn-open-issue").onclick = () => openNewIssueModal(rid, repoPath, () => render(container));
    container.querySelector("#btn-issue-cache").onclick = async () => {
      const r = await RG.apiPost("/api/rad/issue/action", { action: "cache", rid, path: repoPath });
      if (RG.handleCmdResult(r, "Re-cached issues")) render(container);
    };
    const sEl = container.querySelector("#iss-search");
    sEl.oninput = () => {
      searchText = sEl.value;
      render(container);
    };
    container.querySelectorAll("[data-ist]").forEach((b) => {
      b.onclick = () => {
        stateFilter = b.dataset.ist;
        render(container);
      };
    });
    container.querySelector("#iss-mine").onchange = (e) => {
      assignedFilter = e.target.checked ? "me" : "";
      render(container);
    };

    const listEl = container.querySelector("#issue-list");
    for (const iss of issues) {
      const row = document.createElement("div");
      row.className = `item-row ${iss.id === selectedIssueId ? "selected" : ""}`;
      const stCls = iss.effective_state === "solved" ? "badge-purple" : iss.state === "open" ? "badge-open" : "badge-closed";
      row.innerHTML = `
        <div class="item-title">${RG.esc(iss.title)}</div>
        <div class="item-meta">
          <span class="badge ${stCls}">${RG.esc(iss.effective_state)}</span>
          <span class="mono">${RG.esc(iss.short_id)}</span>
          <span>by ${RG.esc(RG.shortId(iss.author, 12))}</span>
          <span>· ${iss.comment_count} comment(s)</span>
        </div>
        ${iss.labels.length ? `<div style="margin-top:4px;display:flex;gap:4px;flex-wrap:wrap">${iss.labels.map((l) => `<span class="badge badge-muted">${RG.esc(l)}</span>`).join("")}</div>` : ""}
      `;
      row.onclick = () => {
        selectedIssueId = iss.id;
        render(container);
      };
      listEl.appendChild(row);
    }

    if (selectedIssueId) {
      await renderDetail(container.querySelector("#issue-detail"), rid, repoPath, selectedIssueId, () => render(container));
    }
  }

  async function renderDetail(el, rid, repoPath, issueId, onRefresh) {
    el.innerHTML = `<div class="loading-state">Loading issue…</div>`;
    const res = await RG.apiGet("/api/rad/issue", { id: issueId, rid, path: repoPath });
    if (!res.ok || !res.data) {
      el.innerHTML = `<div class="empty-state"><p>${RG.esc(res.stderr || "Unable to load issue")}</p></div>`;
      return;
    }

    const iss = res.data;
    const stObj = iss.state || {};
    const effState = stObj.status === "closed" && stObj.reason === "solved" ? "solved" : (stObj.status || "open");
    const stCls = effState === "solved" ? "badge-purple" : effState === "open" ? "badge-open" : "badge-closed";
    const labels = iss.labels || [];
    const assignees = iss.assignees || [];
    const commentsMap = (iss.thread && iss.thread.comments) || {};
    const comments = Object.entries(commentsMap)
      .filter(([, c]) => c && typeof c === "object")
      .map(([cid, c]) => ({ id: cid, ...c }))
      .sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0));

    const rootComment = comments.find((c) => c.id === issueId) || comments[0];
    const replies = comments.filter((c) => c !== rootComment);
    const rootBody = rootComment
      ? (rootComment.edits && rootComment.edits.length ? rootComment.edits[rootComment.edits.length - 1].body : rootComment.body) || ""
      : "";

    el.innerHTML = `
      <div class="pane-header" style="flex-direction:column;align-items:stretch;gap:8px">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <span class="badge ${stCls}">${RG.esc(effState.toUpperCase())}</span>
              <h2 style="font-size:15.5px">${RG.esc(iss.title || "(untitled)")}</h2>
              <span class="mono muted">#${RG.esc(issueId.slice(0, 7))}</span>
            </div>
            <div class="item-meta" style="margin-top:5px">
              <span>Labels: ${labels.map((l) => `<span class="badge badge-accent">${RG.esc(l)}</span>`).join(" ") || "<span class='muted'>none</span>"}</span>
              <span>Assignees: ${assignees.map((a) => `<span class="badge badge-muted">${RG.esc(RG.shortId(a, 12))}</span>`).join(" ") || "<span class='muted'>none</span>"}</span>
            </div>
          </div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end">
            <select class="select" id="ia-state" style="width:auto;padding:2px 8px">
              <option value="open" ${effState === "open" ? "selected" : ""}>State: Open</option>
              <option value="closed" ${effState === "closed" ? "selected" : ""}>State: Closed</option>
              <option value="solved" ${effState === "solved" ? "selected" : ""}>State: Solved</option>
            </select>
            <button class="btn btn-xs" id="ia-edit">Edit</button>
            <button class="btn btn-xs" id="ia-labels">Labels</button>
            <button class="btn btn-xs" id="ia-assign">Assignees</button>
            <button class="btn btn-xs" id="ia-react">React 😀</button>
            <button class="btn btn-xs btn-danger" id="ia-delete">Delete</button>
          </div>
        </div>
        <label class="checkbox-row"><input type="checkbox" id="ia-no-announce" ${RG.state.announceDefault ? "" : "checked"} /> Do not announce (--no-announce)</label>
      </div>

      <div class="pane-scroll" style="padding:14px 16px">
        <div class="thread-card">
          <div class="thread-header">
            <strong>${RG.esc(RG.shortId(rootComment && rootComment.author, 18))}</strong>
            <span class="muted">${RG.fmtTime(rootComment && rootComment.timestamp)}</span>
          </div>
          <div class="thread-body">${RG.esc(rootBody || "(No description)")}</div>
          ${rootComment && rootComment.reactions && rootComment.reactions.length
            ? `<div class="thread-footer">${rootComment.reactions.map((rx) => `<span class="reaction-pill">${RG.esc(rx[1] || rx.emoji || rx)}</span>`).join("")}</div>`
            : ""}
        </div>

        <h3 style="margin:14px 0 8px;font-size:13px">Comments (${replies.length})</h3>
        ${replies.map((c) => {
          const txt = (c.edits && c.edits.length ? c.edits[c.edits.length - 1].body : c.body) || "";
          const isNested = c.replyTo && c.replyTo !== issueId;
          return `<div class="thread-card ${isNested ? "thread-reply" : ""}">
            <div class="thread-header">
              <div><strong>${RG.esc(RG.shortId(c.author, 18))}</strong> <span class="mono muted">#${RG.esc(c.id.slice(0, 7))}</span></div>
              <div style="display:flex;gap:4px;align-items:center">
                <span class="muted">${RG.fmtTime(c.timestamp)}</span>
                <button class="btn btn-xs" data-ic="reply" data-cid="${RG.esc(c.id)}">Reply</button>
                <button class="btn btn-xs" data-ic="edit" data-cid="${RG.esc(c.id)}" data-body="${RG.esc(txt)}">Edit</button>
                <button class="btn btn-xs" data-ic="react" data-cid="${RG.esc(c.id)}">😀</button>
              </div>
            </div>
            <div class="thread-body">${RG.esc(txt)}</div>
          </div>`;
        }).join("") || `<p class="muted">No comments yet.</p>`}

        <div class="card" style="margin-top:14px">
          <div class="form-group">
            <label class="form-label">Add Comment</label>
            <textarea class="textarea" id="ic-new-msg" placeholder="Write a comment…"></textarea>
          </div>
          <button class="btn btn-primary btn-sm" id="ic-post">Post Comment</button>
        </div>
      </div>
    `;

    const doAct = async (action, extra, okMsg) => {
      const r = await RG.apiPost("/api/rad/issue/action", {
        action,
        issue_id: issueId,
        rid,
        path: repoPath,
        no_announce: el.querySelector("#ia-no-announce").checked,
        ...extra,
      });
      if (RG.handleCmdResult(r, okMsg)) onRefresh();
    };

    el.querySelector("#ia-state").onchange = (e) => doAct("state", { state: e.target.value }, `Marked issue ${e.target.value}`);

    el.querySelector("#ia-edit").onclick = () => {
      RG.openModal({
        title: "Edit Issue (rad issue edit)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Title</label><input class="input" id="ie-title" value="${RG.esc(iss.title || "")}" /></div>
          <div class="form-group"><label class="form-label">Description</label><textarea class="textarea" id="ie-desc">${RG.esc(rootBody)}</textarea></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Save Changes",
            cls: "btn-primary",
            onClick: (m) => doAct("edit", { title: m.querySelector("#ie-title").value, description: m.querySelector("#ie-desc").value }, "Updated issue"),
          },
        ],
      });
    };

    el.querySelector("#ia-labels").onclick = () => {
      RG.openModal({
        title: "Issue Labels (rad issue label)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Add Labels (comma-separated)</label><input class="input" id="il-add" placeholder="bug, enhancement" /></div>
          <div class="form-group"><label class="form-label">Delete Labels (comma-separated)</label><input class="input" id="il-del" placeholder="${RG.esc(labels.join(", "))}" /></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Apply",
            cls: "btn-primary",
            onClick: (m) => doAct("label", {
              add: m.querySelector("#il-add").value.split(",").map((s) => s.trim()).filter(Boolean),
              delete: m.querySelector("#il-del").value.split(",").map((s) => s.trim()).filter(Boolean),
            }, "Updated labels"),
          },
        ],
      });
    };

    el.querySelector("#ia-assign").onclick = () => {
      RG.openModal({
        title: "Issue Assignees (rad issue assign)",
        bodyHtml: `
          <div class="form-group"><label class="form-label">Add Assignee DIDs (comma-separated)</label><input class="input mono" id="ias-add" placeholder="did:key:z6Mk…" /></div>
          <div class="form-group"><label class="form-label">Remove Assignee DIDs (comma-separated)</label><input class="input mono" id="ias-del" placeholder="${RG.esc(assignees.join(", "))}" /></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Apply",
            cls: "btn-primary",
            onClick: (m) => doAct("assign", {
              add: m.querySelector("#ias-add").value.split(",").map((s) => s.trim()).filter(Boolean),
              delete: m.querySelector("#ias-del").value.split(",").map((s) => s.trim()).filter(Boolean),
            }, "Updated assignees"),
          },
        ],
      });
    };

    el.querySelector("#ia-react").onclick = () => {
      RG.openModal({
        title: "React to Issue (rad issue react)",
        bodyHtml: `<div class="form-group"><label class="form-label">Emoji</label><input class="input" id="ir-em" value="👍" /></div>`,
        buttons: [
          { label: "Cancel" },
          { label: "React", cls: "btn-primary", onClick: (m) => doAct("react", { emoji: m.querySelector("#ir-em").value.trim() || "👍" }, "Added reaction") },
        ],
      });
    };

    el.querySelector("#ia-delete").onclick = () => {
      RG.openModal({
        title: "Delete Issue?",
        bodyHtml: `<p>Delete issue <code>${RG.esc(issueId)}</code> using <code>rad issue delete</code>?</p>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Delete",
            cls: "btn-danger",
            onClick: async () => {
              await doAct("delete", {}, "Deleted issue");
              selectedIssueId = null;
            },
          },
        ],
      });
    };

    el.querySelector("#ic-post").onclick = () => {
      const msg = el.querySelector("#ic-new-msg").value.trim();
      if (!msg) return RG.toast("Comment cannot be empty", "err");
      doAct("comment", { message: msg }, "Posted comment");
    };

    el.querySelectorAll("[data-ic]").forEach((b) => {
      b.onclick = () => {
        const mode = b.dataset.ic;
        const cid = b.dataset.cid;
        if (mode === "react") {
          return RG.openModal({
            title: "React to Comment",
            bodyHtml: `<div class="form-group"><label class="form-label">Emoji</label><input class="input" id="icr-em" value="👍" /></div>`,
            buttons: [
              { label: "Cancel" },
              { label: "React", cls: "btn-primary", onClick: (m) => doAct("react", { emoji: m.querySelector("#icr-em").value.trim() || "👍", to: cid }, "Reacted to comment") },
            ],
          });
        }
        RG.openModal({
          title: mode === "edit" ? "Edit Comment" : "Reply to Comment",
          bodyHtml: `<div class="form-group"><label class="form-label">Message</label><textarea class="textarea" id="ic-txt">${RG.esc(b.dataset.body || "")}</textarea></div>`,
          buttons: [
            { label: "Cancel" },
            {
              label: mode === "edit" ? "Save Edit" : "Post Reply",
              cls: "btn-primary",
              onClick: (m) => doAct("comment", {
                message: m.querySelector("#ic-txt").value,
                edit: mode === "edit" ? cid : "",
                reply_to: mode === "reply" ? cid : "",
              }, mode === "edit" ? "Edited comment" : "Posted reply"),
            },
          ],
        });
      };
    });
  }

  function openNewIssueModal(rid, repoPath, onDone) {
    RG.openModal({
      title: "Open New Issue (rad issue open)",
      width: "600px",
      bodyHtml: `
        <div class="form-group"><label class="form-label">Title</label><input class="input" id="ni-title" placeholder="Concise issue summary" /></div>
        <div class="form-group"><label class="form-label">Description</label><textarea class="textarea" id="ni-desc" style="min-height:110px" placeholder="Details, repro steps, context…"></textarea></div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Labels (comma-separated)</label><input class="input" id="ni-labels" placeholder="bug, docs" /></div>
          <div class="form-group"><label class="form-label">Assignee DIDs (comma-separated)</label><input class="input mono" id="ni-assign" placeholder="did:key:z6Mk…" /></div>
        </div>
      `,
      buttons: [
        { label: "Cancel" },
        {
          label: "Open Issue",
          cls: "btn-primary",
          onClick: async (m) => {
            const title = m.querySelector("#ni-title").value.trim();
            if (!title) { RG.toast("Title is required", "err"); return false; }
            const r = await RG.apiPost("/api/rad/issue/action", {
              action: "open",
              rid,
              path: repoPath,
              title,
              description: m.querySelector("#ni-desc").value,
              labels: m.querySelector("#ni-labels").value.split(",").map((s) => s.trim()).filter(Boolean),
              assignees: m.querySelector("#ni-assign").value.split(",").map((s) => s.trim()).filter(Boolean),
            });
            if (RG.handleCmdResult(r, "Opened issue")) onDone();
          },
        },
      ],
    });
  }

  return { render };
})();
