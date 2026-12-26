/* Unified & Split Git Diff parser and interactive hunk-level renderer */

window.RG = window.RG || {};

RG.diff = (function () {
  function parse(diffText) {
    if (!diffText || !diffText.trim()) return [];
    const lines = diffText.replace(/\r?\n$/, "").split(/\r?\n/);
    const files = [];
    let currentFile = null;
    let currentHunk = null;
    let oldLine = 0;
    let newLine = 0;

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (line.startsWith("diff --git ")) {
        currentFile = { header: [line], oldPath: "", newPath: "", hunks: [], binary: false };
        const m = line.match(/^diff --git a\/(.+) b\/(.+)$/);
        if (m) {
          currentFile.oldPath = m[1];
          currentFile.newPath = m[2];
        }
        files.push(currentFile);
        currentHunk = null;
        continue;
      }
      if (!currentFile) {
        if (line.startsWith("--- ") || line.startsWith("+++ ") || line.startsWith("@@ ")) {
          currentFile = { header: [], oldPath: "", newPath: "", hunks: [], binary: false };
          files.push(currentFile);
        } else {
          continue;
        }
      }
      if (line.startsWith("@@ ")) {
        const m = line.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/);
        oldLine = m ? parseInt(m[1], 10) : 1;
        newLine = m ? parseInt(m[3], 10) : 1;
        currentHunk = {
          header: line,
          oldStart: oldLine,
          newStart: newLine,
          lines: [],
        };
        currentFile.hunks.push(currentHunk);
        continue;
      }
      if (!currentHunk) {
        currentFile.header.push(line);
        if (line.startsWith("--- ")) currentFile.oldPath = line.slice(4).replace(/^a\//, "");
        if (line.startsWith("+++ ")) currentFile.newPath = line.slice(4).replace(/^b\//, "");
        if (line.includes("Binary files ")) currentFile.binary = true;
        continue;
      }
      if (line.startsWith("+")) {
        currentHunk.lines.push({ type: "add", oldNo: "", newNo: newLine++, text: line.slice(1), raw: line });
      } else if (line.startsWith("-")) {
        currentHunk.lines.push({ type: "del", oldNo: oldLine++, newNo: "", text: line.slice(1), raw: line });
      } else if (line.startsWith("\\")) {
        currentHunk.lines.push({ type: "meta", oldNo: "", newNo: "", text: line, raw: line });
      } else {
        currentHunk.lines.push({ type: "ctx", oldNo: oldLine++, newNo: newLine++, text: line.slice(1), raw: line });
      }
    }
    return files;
  }

  function buildHunkPatch(file, hunk) {
    const headerLines = file.header.filter(
      (l) =>
        l.startsWith("diff --git") ||
        l.startsWith("--- ") ||
        l.startsWith("+++ ") ||
        l.startsWith("new file mode") ||
        l.startsWith("deleted file mode")
    );
    const bodyLines = hunk.lines.map((l) => l.raw);
    return [...headerLines, hunk.header, ...bodyLines, ""].join("\n");
  }

  function renderUnifiedHunk(hunk) {
    let rows = "";
    for (const ln of hunk.lines) {
      const cls = ln.type === "add" ? "diff-line-add" : ln.type === "del" ? "diff-line-del" : "";
      const sig = ln.type === "add" ? "+" : ln.type === "del" ? "-" : " ";
      rows += `<tr class="${cls}">
        <td class="diff-ln">${ln.oldNo}</td>
        <td class="diff-ln">${ln.newNo}</td>
        <td class="diff-sig">${sig}</td>
        <td>${RG.esc(ln.text)}</td>
      </tr>`;
    }
    return `<table class="diff-table"><tbody>${rows}</tbody></table>`;
  }

  function renderSplitHunk(hunk) {
    // Pair consecutive deletions and additions side-by-side
    const pairs = [];
    const lines = hunk.lines;
    let i = 0;
    while (i < lines.length) {
      const cur = lines[i];
      if (cur.type === "ctx" || cur.type === "meta") {
        pairs.push([cur, cur]);
        i++;
      } else {
        const dels = [];
        const adds = [];
        while (i < lines.length && lines[i].type === "del") dels.push(lines[i++]);
        while (i < lines.length && lines[i].type === "add") adds.push(lines[i++]);
        const n = Math.max(dels.length, adds.length);
        for (let k = 0; k < n; k++) {
          pairs.push([dels[k] || null, adds[k] || null]);
        }
      }
    }
    let rows = "";
    for (const [L, R] of pairs) {
      const lCls = L && L.type === "del" ? "diff-line-del" : "";
      const rCls = R && R.type === "add" ? "diff-line-add" : "";
      rows += `<tr>
        <td class="diff-ln ${lCls}">${L ? L.oldNo : ""}</td>
        <td class="${lCls}" style="width:calc(50% - 46px);border-right:1px solid var(--border)">${L ? RG.esc(L.text) : ""}</td>
        <td class="diff-ln ${rCls}">${R ? R.newNo : ""}</td>
        <td class="${rCls}" style="width:calc(50% - 46px)">${R ? RG.esc(R.text) : ""}</td>
      </tr>`;
    }
    return `<table class="diff-table"><tbody>${rows}</tbody></table>`;
  }

  function render(container, diffText, opts = {}) {
    const mode = opts.mode || RG.state.diffMode || "unified";
    const files = parse(diffText);
    if (!files.length) {
      container.innerHTML = `<div class="empty-state"><p>${RG.esc(opts.emptyText || "No textual diff to display.")}</p></div>`;
      return;
    }

    container.innerHTML = "";
    files.forEach((file, fIdx) => {
      const card = document.createElement("div");
      card.className = "diff-file-card";
      const displayName = file.newPath || file.oldPath || "diff";
      let html = `<div class="diff-file-header">
        <span>${RG.esc(displayName)}</span>
        <span class="muted">${file.hunks.length} hunk(s)</span>
      </div>`;

      if (file.binary) {
        html += `<div style="padding:14px" class="muted">Binary file differs.</div>`;
      } else {
        file.hunks.forEach((hunk, hIdx) => {
          let hunkBtns = "";
          if (opts.onStageHunk && !opts.staged) {
            hunkBtns += `<button class="btn btn-xs btn-success" data-act="stage-hunk" data-f="${fIdx}" data-h="${hIdx}">Stage Hunk</button> `;
          }
          if (opts.onUnstageHunk && opts.staged) {
            hunkBtns += `<button class="btn btn-xs" data-act="unstage-hunk" data-f="${fIdx}" data-h="${hIdx}">Unstage Hunk</button> `;
          }
          if (opts.onDiscardHunk && !opts.staged) {
            hunkBtns += `<button class="btn btn-xs btn-danger" data-act="discard-hunk" data-f="${fIdx}" data-h="${hIdx}">Discard Hunk</button>`;
          }
          html += `<div class="diff-hunk-header">
            <span>${RG.esc(hunk.header)}</span>
            <span>${hunkBtns}</span>
          </div>`;
          html += mode === "split" ? renderSplitHunk(hunk) : renderUnifiedHunk(hunk);
        });
      }
      card.innerHTML = html;
      container.appendChild(card);
    });

    container.querySelectorAll("[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const f = files[parseInt(btn.dataset.f, 10)];
        const h = f.hunks[parseInt(btn.dataset.h, 10)];
        const patch = buildHunkPatch(f, h);
        if (btn.dataset.act === "stage-hunk" && opts.onStageHunk) opts.onStageHunk(patch);
        if (btn.dataset.act === "unstage-hunk" && opts.onUnstageHunk) opts.onUnstageHunk(patch);
        if (btn.dataset.act === "discard-hunk" && opts.onDiscardHunk) opts.onDiscardHunk(patch);
      });
    });
  }

  return { parse, render };
})();
