/* Settings: Profile/Auth (rad self/auth/version/path/debug), Config (rad config), and COB Explorer (rad cob) */

window.RG = window.RG || {};
RG.views = RG.views || {};

RG.views.settings = (function () {
  let subtab = "profile"; // profile | config | cob
  let cobType = "xyz.radicle.patch";
  let cobRid = "";

  async function render(container) {
    container.innerHTML = `
      <div class="subtabs">
        <button class="subtab ${subtab === "profile" ? "active" : ""}" data-st="profile">Identity, Auth &amp; Diagnostics</button>
        <button class="subtab ${subtab === "config" ? "active" : ""}" data-st="config">Radicle Config (rad config)</button>
        <button class="subtab ${subtab === "cob" ? "active" : ""}" data-st="cob">COB Explorer (rad cob)</button>
      </div>
      <div class="page-scroll" id="set-body"><div class="loading-state">Loading…</div></div>
    `;

    container.querySelectorAll("[data-st]").forEach((t) => {
      t.onclick = () => {
        subtab = t.dataset.st;
        render(container);
      };
    });

    const body = container.querySelector("#set-body");
    if (subtab === "profile") await renderProfile(body);
    else if (subtab === "config") await renderConfig(body);
    else if (subtab === "cob") await renderCob(body);
  }

  async function renderProfile(body) {
    const [selfInfo, ver, pathInfo, gitIdentRes] = await Promise.all([
      RG.apiGet("/api/rad/self"),
      RG.apiGet("/api/rad/version"),
      RG.apiGet("/api/rad/path"),
      RG.apiGet("/api/git/identity", { path: RG.repoPath() }),
    ]);

    const appState = (RG.state.bootstrap && RG.state.bootstrap.state) || {};
    const gi = (gitIdentRes && gitIdentRes.identity) || {};
    const giMode = appState.git_identity_mode || gi.mode || "system";
    const giName = appState.git_user_name || gi.configured_name || "";
    const giEmail = appState.git_user_email || gi.configured_email || "";
    const activeRepo = RG.state.activeRepo;

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Git Commit Identity (Separate / Anonymous)</h3>
          <span class="badge ${gi.source === "radiclegit" ? "badge-rad" : "badge-muted"}">
            Active: ${RG.esc(gi.name || "(unset)")} &lt;${RG.esc(gi.email || "unset")}&gt; (${RG.esc(gi.source || "unset")})
          </span>
        </div>
        <p class="muted" style="margin-top:0">
          Keep commits made inside RadicleGIT separate from your global <code>~/.gitconfig</code> (e.g., GitHub name/email). When enabled, RadicleGIT stamps every commit, merge, rebase, cherry-pick, revert, stash, and annotated tag with this dedicated author and committer identity.
        </p>
        <div class="form-group">
          <label class="form-label">Identity Scope</label>
          <select class="select" id="gi-mode">
            <option value="system" ${giMode === "system" ? "selected" : ""}>Use system / repository git config (~/.gitconfig)</option>
            <option value="custom_all" ${giMode === "custom_all" ? "selected" : ""}>Use RadicleGIT dedicated identity for ALL repositories</option>
            <option value="custom_radicle" ${giMode === "custom_radicle" ? "selected" : ""}>Use RadicleGIT dedicated identity for Radicle repositories only</option>
          </select>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label class="form-label">Git Alias / Author Name</label>
            <div class="input-group">
              <input class="input" id="gi-name" value="${RG.esc(giName)}" placeholder="${RG.esc(selfInfo.alias || "e.g. anon-dev")}" />
              <button class="btn btn-sm" type="button" id="gi-fill-alias" title="Fill with your Radicle node alias">Use Radicle Alias</button>
            </div>
          </div>
          <div class="form-group">
            <label class="form-label">Git Author Email</label>
            <div class="input-group">
              <input class="input mono" id="gi-email" value="${RG.esc(giEmail)}" placeholder="${RG.esc((selfInfo.alias || "anon") + "@users.noreply.radicle.local")}" />
              <button class="btn btn-sm" type="button" id="gi-gen-email" title="Generate a pseudonymous noreply email from your Radicle alias/NID">Anonymous Email</button>
            </div>
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <button class="btn btn-primary btn-sm" id="btn-save-git-identity">Save Git Identity</button>
          ${activeRepo ? `<button class="btn btn-sm" id="btn-apply-repo-git-identity" title="Also write user.name & user.email into ${RG.esc(activeRepo.name)}/.git/config for terminal git">Write to ${RG.esc(activeRepo.name)} .git/config</button>` : ""}
          <span class="muted" style="font-size:11.5px">Stored in RadicleGIT's own <code>state.json</code>; never modifies your global <code>~/.gitconfig</code>.</span>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Local Radicle Identity (<code>rad self</code>)</h3>
          <div style="display:flex;gap:6px">
            <button class="btn btn-sm btn-primary" id="btn-rad-auth">Authenticate / Init Profile (rad auth)</button>
            <button class="btn btn-sm" id="btn-rad-debug">Generate Debug Report (rad debug)</button>
          </div>
        </div>
        <table class="data-table">
          <tbody>
            <tr><th style="width:180px">Alias</th><td><strong>${RG.esc(selfInfo.alias || "—")}</strong></td></tr>
            <tr><th>DID</th><td class="mono">${RG.esc(selfInfo.did || "Not authenticated")} <button class="btn btn-xs" id="cp-did">Copy</button></td></tr>
            <tr><th>Node ID (NID)</th><td class="mono">${RG.esc(selfInfo.nid || "—")} <button class="btn btn-xs" id="cp-nid">Copy</button></td></tr>
            <tr><th>SSH Fingerprint</th><td class="mono">${RG.esc(selfInfo.ssh_fingerprint || "—")}</td></tr>
            <tr><th>SSH Public Key</th><td class="mono" style="word-break:break-all">${RG.esc(selfInfo.ssh_key || "—")} <button class="btn btn-xs" id="cp-ssh">Copy</button></td></tr>
            <tr><th>Radicle Home (<code>rad path</code>)</th><td class="mono">${RG.esc(pathInfo.path || selfInfo.home || "—")}</td></tr>
            <tr><th>Config Path</th><td class="mono">${RG.esc(selfInfo.config_path || "—")}</td></tr>
            <tr><th>CLI Version (<code>rad version</code>)</th><td class="mono">${RG.esc(ver.version || ver.raw || "—")} (${RG.esc(ver.commit || "")})</td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">RadicleGIT Desktop Preferences</h3></div>
        <div class="form-row">
          <div class="form-group">
            <label class="form-label">External Editor Command (blank = auto-detect)</label>
            <input class="input mono" id="pref-ed" value="${RG.esc(appState.external_editor || "")}" placeholder="code / zed / codium" />
          </div>
          <div class="form-group">
            <label class="form-label">External Terminal Command (blank = auto-detect)</label>
            <input class="input mono" id="pref-term" value="${RG.esc(appState.external_terminal || "")}" placeholder="kitty / alacritty / konsole" />
          </div>
        </div>
        <button class="btn btn-primary btn-sm" id="btn-save-prefs">Save Preferences</button>
      </div>
    `;

    body.querySelector("#gi-fill-alias").onclick = () => {
      const alias = (selfInfo.alias || "").trim() || "radicle-user";
      body.querySelector("#gi-name").value = alias;
      if (body.querySelector("#gi-mode").value === "system") {
        body.querySelector("#gi-mode").value = "custom_radicle";
      }
    };
    body.querySelector("#gi-gen-email").onclick = () => {
      const rawAlias = (body.querySelector("#gi-name").value.trim() || selfInfo.alias || "anon")
        .toLowerCase()
        .replace(/[^a-z0-9._-]+/g, "-")
        .replace(/^-+|-+$/g, "") || "anon";
      const nidTag = (selfInfo.nid || "").slice(-8).toLowerCase();
      body.querySelector("#gi-email").value = nidTag
        ? `${rawAlias}+${nidTag}@users.noreply.radicle.local`
        : `${rawAlias}@users.noreply.radicle.local`;
      if (body.querySelector("#gi-mode").value === "system") {
        body.querySelector("#gi-mode").value = "custom_radicle";
      }
    };
    body.querySelector("#btn-save-git-identity").onclick = async () => {
      const mode = body.querySelector("#gi-mode").value;
      const name = body.querySelector("#gi-name").value.trim();
      const email = body.querySelector("#gi-email").value.trim();
      if (mode !== "system" && (!name || !email)) {
        return RG.toast("Enter both a Git alias/name and email when dedicated identity is enabled", "err");
      }
      const r = await RG.apiPost("/api/preferences", {
        git_identity_mode: mode,
        git_user_name: name,
        git_user_email: email,
      });
      if (r.ok) {
        RG.toast(mode === "system" ? "Switched back to system git identity" : `Saved dedicated Git identity: ${name} <${email}>`, "ok");
        await RG.app.refreshHeaderOnly();
        renderProfile(body);
      }
    };
    const applyRepoBtn = body.querySelector("#btn-apply-repo-git-identity");
    if (applyRepoBtn && activeRepo) {
      applyRepoBtn.onclick = async () => {
        const name = body.querySelector("#gi-name").value.trim();
        const email = body.querySelector("#gi-email").value.trim();
        if (!name || !email) return RG.toast("Enter both a Git name and email first", "err");
        const r = await RG.apiPost("/api/git/identity/apply-local", { path: activeRepo.path, name, email });
        if (RG.handleCmdResult(r, `Wrote identity to ${activeRepo.name}/.git/config`)) {
          await RG.app.refreshHeaderOnly();
          renderProfile(body);
        }
      };
    }

    body.querySelector("#cp-did").onclick = () => RG.copyText(selfInfo.did || "", "Copied DID");
    body.querySelector("#cp-nid").onclick = () => RG.copyText(selfInfo.nid || "", "Copied NID");
    body.querySelector("#cp-ssh").onclick = () => RG.copyText(selfInfo.ssh_key || "", "Copied SSH public key");

    body.querySelector("#btn-rad-auth").onclick = () => {
      RG.openModal({
        title: "Radicle Auth (rad auth --stdin)",
        bodyHtml: `
          <p class="muted">Unlock your existing Radicle key into <code>ssh-agent</code> or initialize a new identity. Passphrase is sent via stdin and never logged.</p>
          <div class="form-group"><label class="form-label">Alias (only needed when initializing a new profile)</label><input class="input" id="au-alias" placeholder="e.g. alice" /></div>
          <div class="form-group"><label class="form-label">Passphrase</label><input class="input" type="password" id="au-pass" placeholder="Leave empty if key has no passphrase" /></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Authenticate",
            cls: "btn-primary",
            onClick: async (m) => {
              const r = await RG.apiPost("/api/rad/auth", {
                alias: m.querySelector("#au-alias").value.trim() || null,
                passphrase: m.querySelector("#au-pass").value,
              });
              if (RG.handleCmdResult(r, "Authenticated with Radicle")) {
                RG.app.refreshAll();
                renderProfile(body);
              }
            },
          },
        ],
      });
    };

    body.querySelector("#btn-rad-debug").onclick = async () => {
      const r = await RG.apiPost("/api/rad/debug");
      RG.openModal({
        title: "Radicle Debug Output (rad debug)",
        width: "700px",
        bodyHtml: `<pre class="code-block">${RG.esc(r.stdout || r.stderr)}</pre>`,
        buttons: [
          { label: "Copy All", onClick: () => { RG.copyText(r.stdout || ""); return false; } },
          { label: "Close" },
        ],
      });
    };

    body.querySelector("#btn-save-prefs").onclick = async () => {
      const r = await RG.apiPost("/api/preferences", {
        external_editor: body.querySelector("#pref-ed").value.trim(),
        external_terminal: body.querySelector("#pref-term").value.trim(),
      });
      if (r.ok) RG.toast("Saved desktop preferences", "ok");
    };
  }

  async function renderConfig(body) {
    const [cfgRes, schemaRes] = await Promise.all([
      RG.apiGet("/api/rad/config"),
      RG.apiGet("/api/rad/config/schema"),
    ]);
    const cfg = cfgRes.data || {};
    const node = cfg.node || {};
    const seedingPolicy = node.seedingPolicy || {};

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Visual Radicle Configuration Editor</h3>
          <div style="display:flex;gap:6px">
            <button class="btn btn-sm" id="cfg-init-btn">Initialize Config (rad config init)</button>
            <button class="btn btn-sm" id="cfg-schema-btn">View JSON Schema (rad config schema)</button>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Node Alias</label><input class="input" id="cf-alias" value="${RG.esc(node.alias || "")}" /></div>
          <div class="form-group">
            <label class="form-label">Network</label>
            <select class="select" id="cf-net">
              <option value="main" ${node.network === "main" ? "selected" : ""}>main</option>
              <option value="test" ${node.network === "test" ? "selected" : ""}>test</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Default Seeding Policy</label>
            <select class="select" id="cf-sp">
              <option value="block" ${seedingPolicy.default === "block" ? "selected" : ""}>block</option>
              <option value="allow" ${seedingPolicy.default === "allow" ? "selected" : ""}>allow</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Log Level</label>
            <select class="select" id="cf-log">
              ${["ERROR", "WARN", "INFO", "DEBUG", "TRACE"].map((l) => `<option value="${l}" ${node.log === l ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label class="form-label">Public Explorer URL Template</label><input class="input mono" id="cf-exp" value="${RG.esc(cfg.publicExplorer || "")}" /></div>
          <div class="form-group">
            <label class="form-label">Relay Mode</label>
            <select class="select" id="cf-relay">
              ${["auto", "always", "never"].map((m) => `<option value="${m}" ${node.relay === m ? "selected" : ""}>${m}</option>`).join("")}
            </select>
          </div>
          <div class="form-group"><label class="form-label">Workers</label><input class="input" type="number" id="cf-workers" value="${RG.esc(node.workers ?? 8)}" /></div>
        </div>
        <div class="form-group">
          <label class="form-label">Preferred Seeds (one per line)</label>
          <textarea class="textarea textarea-mono" id="cf-seeds">${RG.esc((cfg.preferredSeeds || []).join("\n"))}</textarea>
        </div>
        <button class="btn btn-primary btn-sm" id="cf-apply-visual">Apply Form to JSON &amp; Save</button>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Full <code>config.json</code> Editor (Validated &amp; Rollback-Safe)</h3>
          <button class="btn btn-primary btn-sm" id="cf-save-raw">Validate &amp; Save JSON</button>
        </div>
        <textarea class="textarea textarea-mono" id="cf-raw" style="min-height:320px">${RG.esc(JSON.stringify(cfg, null, 2))}</textarea>
      </div>
    `;

    body.querySelector("#cfg-schema-btn").onclick = () => {
      RG.openModal({
        title: "Radicle Config JSON Schema (rad config schema)",
        width: "760px",
        bodyHtml: `<pre class="code-block" style="max-height:65vh">${RG.esc(schemaRes.raw || JSON.stringify(schemaRes.schema, null, 2))}</pre>`,
        buttons: [{ label: "Close" }],
      });
    };

    body.querySelector("#cfg-init-btn").onclick = () => {
      RG.openModal({
        title: "Initialize Config (rad config init)",
        bodyHtml: `<div class="form-group"><label class="form-label">Alias</label><input class="input" id="ci-alias" placeholder="my-node" /></div>`,
        buttons: [
          { label: "Cancel" },
          {
            label: "Init Config",
            cls: "btn-primary",
            onClick: async (m) => {
              const r = await RG.apiPost("/api/rad/config/init", { alias: m.querySelector("#ci-alias").value.trim() });
              if (RG.handleCmdResult(r, "Initialized config")) renderConfig(body);
            },
          },
        ],
      });
    };

    const saveObj = async (obj) => {
      const r = await RG.apiPost("/api/rad/config/save", { config: obj });
      if (r.ok) {
        RG.toast("Saved and verified config.json", "ok");
        renderConfig(body);
      } else {
        RG.toast("Config validation failed", "err", r.error);
      }
    };

    body.querySelector("#cf-apply-visual").onclick = async () => {
      let obj;
      try {
        obj = JSON.parse(body.querySelector("#cf-raw").value);
      } catch (e) {
        return RG.toast("Invalid JSON in raw editor", "err", String(e));
      }
      obj.publicExplorer = body.querySelector("#cf-exp").value.trim();
      obj.preferredSeeds = body.querySelector("#cf-seeds").value.split("\n").map((s) => s.trim()).filter(Boolean);
      obj.node = obj.node || {};
      obj.node.alias = body.querySelector("#cf-alias").value.trim();
      obj.node.network = body.querySelector("#cf-net").value;
      obj.node.log = body.querySelector("#cf-log").value;
      obj.node.relay = body.querySelector("#cf-relay").value;
      obj.node.workers = parseInt(body.querySelector("#cf-workers").value || "8", 10);
      obj.node.seedingPolicy = obj.node.seedingPolicy || {};
      obj.node.seedingPolicy.default = body.querySelector("#cf-sp").value;
      await saveObj(obj);
    };

    body.querySelector("#cf-save-raw").onclick = async () => {
      let obj;
      try {
        obj = JSON.parse(body.querySelector("#cf-raw").value);
      } catch (e) {
        return RG.toast("Invalid JSON syntax", "err", String(e));
      }
      await saveObj(obj);
    };
  }

  async function renderCob(body) {
    if (!cobRid) cobRid = RG.currentRid() || "";
    const listRes = cobRid ? await RG.apiGet("/api/rad/cob/list", { rid: cobRid, type: cobType }) : { ok: false, oids: [] };
    const oids = listRes.oids || [];

    body.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Low-Level Collaborative Objects Workbench (<code>rad cob</code>)</h3>
          <div style="display:flex;gap:6px">
            <button class="btn btn-sm" id="cob-migrate">Migrate COB DB (rad cob migrate)</button>
            <button class="btn btn-sm btn-primary" id="cob-create">+ Create COB (rad cob create)</button>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group" style="flex:2"><label class="form-label">Repository ID (--repo)</label><input class="input mono" id="cob-rid" value="${RG.esc(cobRid)}" placeholder="rad:z…" /></div>
          <div class="form-group" style="flex:2">
            <label class="form-label">COB Typename (--type)</label>
            <input class="input mono" id="cob-type" value="${RG.esc(cobType)}" list="cob-type-presets" />
            <datalist id="cob-type-presets">
              <option value="xyz.radicle.patch"></option>
              <option value="xyz.radicle.issue"></option>
              <option value="xyz.radicle.id"></option>
            </datalist>
          </div>
          <div class="form-group" style="flex:0"><button class="btn btn-primary" id="cob-load">List COBs</button></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Objects (${oids.length})</h3></div>
        ${oids.length === 0 ? `<p class="muted">No COBs found for this repository and typename.</p>` : `
          <table class="data-table">
            <thead><tr><th>Object ID</th><th>Actions</th></tr></thead>
            <tbody>
              ${oids.map((oid) => `<tr>
                <td class="mono">${RG.esc(oid)}</td>
                <td style="white-space:nowrap">
                  <button class="btn btn-xs btn-primary" data-ca="show" data-oid="${RG.esc(oid)}">Show JSON</button>
                  <button class="btn btn-xs" data-ca="log" data-oid="${RG.esc(oid)}">Op Log</button>
                  <button class="btn btn-xs" data-ca="update" data-oid="${RG.esc(oid)}">Update Actions…</button>
                </td>
              </tr>`).join("")}
            </tbody>
          </table>`}
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title" id="cob-out-title">Inspector Output</h3></div>
        <pre class="code-block" id="cob-out">Select an object above to inspect its state or operation log.</pre>
      </div>
    `;

    body.querySelector("#cob-load").onclick = () => {
      cobRid = body.querySelector("#cob-rid").value.trim();
      cobType = body.querySelector("#cob-type").value.trim();
      renderCob(body);
    };

    body.querySelector("#cob-migrate").onclick = async () => {
      const r = await RG.apiPost("/api/rad/cob/migrate");
      RG.handleCmdResult(r, "Migrated COB database");
    };

    body.querySelector("#cob-create").onclick = () => {
      RG.openModal({
        title: "Create Collaborative Object (rad cob create)",
        width: "640px",
        bodyHtml: `
          <div class="form-row">
            <div class="form-group"><label class="form-label">RID</label><input class="input mono" id="cc-rid" value="${RG.esc(cobRid)}" /></div>
            <div class="form-group"><label class="form-label">Typename</label><input class="input mono" id="cc-type" value="${RG.esc(cobType)}" /></div>
          </div>
          <div class="form-group"><label class="form-label">Commit Message (--message)</label><input class="input" id="cc-msg" value="Create COB" /></div>
          <div class="form-group"><label class="form-label">Actions (JSONL — one JSON object per line)</label><textarea class="textarea textarea-mono" id="cc-jsonl" style="min-height:140px" placeholder='{"type":"..."}'></textarea></div>
        `,
        buttons: [
          { label: "Cancel" },
          {
            label: "Create COB",
            cls: "btn-primary",
            onClick: async (m) => {
              const r = await RG.apiPost("/api/rad/cob/create", {
                rid: m.querySelector("#cc-rid").value.trim(),
                type: m.querySelector("#cc-type").value.trim(),
                message: m.querySelector("#cc-msg").value.trim(),
                actions_jsonl: m.querySelector("#cc-jsonl").value,
              });
              if (RG.handleCmdResult(r, "Created COB")) renderCob(body);
            },
          },
        ],
      });
    };

    body.querySelectorAll("[data-ca]").forEach((b) => {
      b.onclick = async () => {
        const act = b.dataset.ca;
        const oid = b.dataset.oid;
        if (act === "show") {
          const r = await RG.apiGet("/api/rad/cob/show", { rid: cobRid, type: cobType, oid, format: "json" });
          body.querySelector("#cob-out-title").textContent = `rad cob show ${oid}`;
          body.querySelector("#cob-out").textContent = r.data ? JSON.stringify(r.data, null, 2) : (r.raw || r.stderr);
        } else if (act === "log") {
          const r = await RG.apiGet("/api/rad/cob/log", { rid: cobRid, type: cobType, oid, format: "json" });
          body.querySelector("#cob-out-title").textContent = `rad cob log ${oid}`;
          body.querySelector("#cob-out").textContent = r.entries ? JSON.stringify(r.entries, null, 2) : (r.raw || r.stderr);
        } else if (act === "update") {
          RG.openModal({
            title: `Update COB ${oid.slice(0, 10)} (rad cob update)`,
            width: "640px",
            bodyHtml: `
              <div class="form-group"><label class="form-label">Message (--message)</label><input class="input" id="cu-msg" value="Update COB" /></div>
              <div class="form-group"><label class="form-label">Actions (JSONL)</label><textarea class="textarea textarea-mono" id="cu-jsonl" style="min-height:140px" placeholder='{"type":"..."}'></textarea></div>
            `,
            buttons: [
              { label: "Cancel" },
              {
                label: "Apply Update",
                cls: "btn-primary",
                onClick: async (m) => {
                  const r = await RG.apiPost("/api/rad/cob/update", {
                    rid: cobRid,
                    type: cobType,
                    oid,
                    message: m.querySelector("#cu-msg").value.trim(),
                    actions_jsonl: m.querySelector("#cu-jsonl").value,
                  });
                  if (RG.handleCmdResult(r, "Updated COB")) renderCob(body);
                },
              },
            ],
          });
        }
      };
    });
  }

  return { render };
})();
