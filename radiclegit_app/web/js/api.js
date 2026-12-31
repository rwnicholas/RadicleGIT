/* API client, shared helpers, modals, toasts, and formatting utilities */

window.RG = window.RG || {};

RG.state = {
  bootstrap: null,
  activeTab: "changes",
  activeRepo: null,
  activeRid: null,
  diffMode: "unified",
  announceDefault: true,
  cliEntries: [],
  hasNativePicker: false,
};

RG.esc = function (str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
};

RG.shortId = function (id, len = 10) {
  if (!id) return "";
  const s = String(id).replace(/^did:key:/, "");
  return s.length > len ? s.slice(0, len) + "…" : s;
};

RG.fmtTime = function (ts) {
  if (!ts) return "";
  const ms = ts > 1e12 ? ts : ts * 1000;
  try {
    return new Date(ms).toLocaleString();
  } catch {
    return String(ts);
  }
};

const _authToken = (function () {
  const meta = document.querySelector('meta[name="radiclegit-token"]');
  const token = meta ? (meta.getAttribute("content") || "").trim() : "";
  if (meta) meta.remove();
  try {
    const url = new URL(window.location.href);
    if (url.searchParams.has("token")) {
      url.searchParams.delete("token");
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    }
  } catch {}
  return token;
})();

RG.apiGet = async function (url, params = {}) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const full = qs.toString() ? `${url}?${qs.toString()}` : url;
  const headers = _authToken ? { "X-RadicleGIT-Token": _authToken } : {};
  const resp = await fetch(full, { cache: "no-store", headers });
  return resp.json();
};

RG.apiPost = async function (url, body = {}) {
  const headers = { "Content-Type": "application/json" };
  if (_authToken) headers["X-RadicleGIT-Token"] = _authToken;
  const resp = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
  return resp.json();
};

RG.toast = function (msg, kind = "info", detail = "") {
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.innerHTML = `<div style="flex:1;min-width:0"><div>${RG.esc(msg)}</div>${
    detail ? `<div class="muted mono" style="margin-top:4px;font-size:11px;max-height:90px;overflow:auto">${RG.esc(detail)}</div>` : ""
  }</div><button class="toast-close" type="button" aria-label="Dismiss notification" title="Dismiss">✕</button>`;
  stack.appendChild(el);
  const timer = setTimeout(() => el.remove(), kind === "err" ? 7000 : 3800);
  const closeBtn = el.querySelector(".toast-close");
  if (closeBtn) {
    closeBtn.onclick = () => {
      clearTimeout(timer);
      el.remove();
    };
  }
};

RG.handleCmdResult = function (res, successMsg) {
  if (res && res.ok) {
    RG.toast(successMsg || "Command succeeded", "ok", (res.stdout || "").trim().slice(0, 260));
    return true;
  }
  const err = (res && (res.stderr || res.error || res.stdout)) || "Command failed";
  RG.toast("Command failed", "err", err.slice(0, 420));
  if (/not found in agent/i.test(err) && typeof RG.openAuthModal === "function") {
    RG.openAuthModal({
      reason: "Your Radicle signing key is not loaded in ssh-agent. Unlock it below, then retry your action.",
    });
  }
  return false;
};

RG.openAuthModal = function ({ reason = "", onSuccess = null } = {}) {
  const auth = (RG.state.bootstrap && RG.state.bootstrap.rad_auth) || {};
  const hasProfile = Boolean(auth.has_profile);
  const aliasHint = auth.alias ? ` (${auth.alias})` : "";
  const agentWarning = auth.agent_available === false
    ? `<div class="muted" style="color:var(--warning);margin-bottom:10px">ssh-agent appears unavailable: ${RG.esc(auth.error || "check SSH_AUTH_SOCK")}.</div>`
    : "";
  const reasonBanner = reason
    ? `<div style="padding:8px 10px;border-radius:6px;background:var(--warning-soft);border:1px solid var(--warning);margin-bottom:12px;font-size:12.5px">${RG.esc(reason)}</div>`
    : "";

  RG.openModal({
    title: hasProfile ? `Unlock Radicle Key${aliasHint}` : "Initialize Radicle Profile (rad auth)",
    bodyHtml: `
      ${reasonBanner}
      ${agentWarning}
      <p class="muted">${
        hasProfile
          ? "Unlock your existing Radicle Ed25519 key into <code>ssh-agent</code> via <code>rad auth --stdin</code>. Passphrase is sent via stdin and never logged."
          : "Initialize a new Radicle identity and load its signing key into <code>ssh-agent</code>. Passphrase is sent via stdin and never logged."
      }</p>
      ${
        hasProfile
          ? ""
          : `<div class="form-group"><label class="form-label">Alias</label><input class="input" id="au-alias" placeholder="e.g. alice" /></div>`
      }
      <div class="form-group">
        <label class="form-label">Passphrase</label>
        <input class="input" type="password" id="au-pass" placeholder="Leave empty if key has no passphrase" />
      </div>
    `,
    onMount: (m) => {
      const targetInput = m.querySelector(hasProfile ? "#au-pass" : "#au-alias");
      if (targetInput) targetInput.focus();
      const passInput = m.querySelector("#au-pass");
      if (passInput) {
        passInput.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            const submitBtn = document.querySelector("#modal-footer .btn-primary");
            if (submitBtn) submitBtn.click();
          }
        });
      }
    },
    buttons: [
      { label: "Cancel" },
      {
        label: hasProfile ? "Unlock Key" : "Authenticate",
        cls: "btn-primary",
        onClick: async (m) => {
          const aliasEl = m.querySelector("#au-alias");
          const r = await RG.apiPost("/api/rad/auth", {
            alias: aliasEl ? (aliasEl.value.trim() || null) : null,
            passphrase: m.querySelector("#au-pass").value,
          });
          if (RG.handleCmdResult(r, hasProfile ? "Radicle key unlocked in ssh-agent" : "Authenticated with Radicle")) {
            if (RG.app && RG.app.refreshAll) await RG.app.refreshAll();
            if (onSuccess) await onSuccess();
            return true;
          }
          return false;
        },
      },
    ],
  });
};

RG.copyText = async function (text, label = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
    RG.toast(label, "ok");
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    RG.toast(label, "ok");
  }
};

RG.pickPath = async function (targetInputEl, mode = "folder", title = "Select Directory") {
  const res = await RG.apiPost("/api/dialog/pick", { mode, title });
  if (res.ok && res.path) {
    targetInputEl.value = res.path;
    targetInputEl.dispatchEvent(new Event("input", { bubbles: true }));
    return res.path;
  }
  if (!res.native) {
    RG.toast("Type or paste the local path directly (native file dialog is active in GTK desktop mode)", "info");
  }
  return null;
};

let _modalSeq = 0;

RG.openModal = function ({ title, bodyHtml, buttons = [], width = "560px", onMount = null }) {
  const mySeq = ++_modalSeq;
  const backdrop = document.getElementById("modal-backdrop");
  const card = document.getElementById("modal-card");
  const titleEl = document.getElementById("modal-title");
  const bodyEl = document.getElementById("modal-body");
  const footerEl = document.getElementById("modal-footer");

  card.style.width = width;
  titleEl.textContent = title;
  bodyEl.innerHTML = bodyHtml;
  footerEl.innerHTML = "";

  for (const b of buttons) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `btn ${b.cls || ""}`;
    btn.textContent = b.label;
    btn.onclick = async () => {
      if (b.onClick) {
        btn.disabled = true;
        try {
          const shouldClose = await b.onClick(bodyEl, btn);
          if (shouldClose !== false && _modalSeq === mySeq) RG.closeModal();
        } finally {
          btn.disabled = false;
        }
      } else {
        if (_modalSeq === mySeq) RG.closeModal();
      }
    };
    footerEl.appendChild(btn);
  }

  backdrop.classList.remove("hidden");
  if (onMount) onMount(bodyEl);
};

RG.closeModal = function () {
  document.getElementById("modal-backdrop").classList.add("hidden");
};

RG.repoPath = function () {
  return RG.state.activeRepo ? RG.state.activeRepo.path : null;
};

RG.currentRid = function () {
  if (RG.state.activeRid) return RG.state.activeRid;
  return RG.state.activeRepo ? RG.state.activeRepo.rad_rid : null;
};
