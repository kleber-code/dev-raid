// Pull request inbox: the card logic, without any DOM (tested with node --test).
export const keyOf = pr => `${pr.project}#${pr.number}`;
export const safeUrl = u => (/^https?:\/\//i.test(String(u || "")) ? String(u) : "");   // never a javascript: link
export const needsYou = pr => !pr.draft && !pr.luna_can_approve;

export function chips(pr) {
  const ci = { passed: ["ok", "✓ Checks passed"], failed: ["bad", "✗ Checks failed"], running: ["warn", "… Checks running"],
               none: ["", "No checks"] }[pr.ci] || ["", "No checks"];
  const v = pr.review?.verdict;
  const rv = v === "approve" ? ["ok", "✓ Review: approve"] : v === "changes_requested" ? ["bad", "✗ Review: changes asked"]
    : ["", "Not reviewed yet"];
  if (v && v !== "none" && pr.review.by) rv[1] = rv[1].replace("Review", `${pr.review.by[0].toUpperCase()}${pr.review.by.slice(1)}`);
  const risk = pr.risk === "high" ? ["high", "⚠ HIGH RISK"] : pr.risk === "low" ? ["ok", "Low risk"] : ["warn", "Normal risk"];
  const out = [ci, rv, risk];
  if (pr.draft) out.push(["", "Draft"]);
  return out.map(([kind, text]) => ({ kind, text }));
}

// The Approve button. A PR that deploys needs two taps: the first only arms it. Drafts and failed checks cannot be
// approved (the server refuses them too).
export const ARM_MS = 5000, GUARD_MS = 400;                  // armed for 5 s; a double click never confirms
export const needsSecondTap = pr => !!pr.deploys;

export function approveLabel(pr, armed) {
  return armed && pr.deploys ? "Approve and deploy" : "Approve";
}

export function approveTap(pr, armedAt, now) {                // armedAt: 0 = not armed
  if (!needsSecondTap(pr)) return { run: true, armedAt: 0 };
  if (!armedAt || now - armedAt > ARM_MS) return { run: false, armedAt: now };
  if (now - armedAt < GUARD_MS) return { run: false, armedAt };
  return { run: true, armedAt: 0 };
}

export function buttons(pr, busy) {
  return { approve: !busy && !pr.draft && pr.ci !== "failed", fix: !busy, reject: !busy };
}

export const canSendFix = (text, busy) => !busy && !!String(text || "").trim();

export const actionBody = (pr, action, comment = "") =>
  ({ project: pr.project, number: pr.number, action, comment: String(comment).trim() });

export const note = pr => pr.draft ? "A draft cannot be approved" : pr.ci === "failed" ? "Checks failed: use Fix"
  : pr.luna_can_approve ? "Luna may approve this one" : "Needs you";

// newest first, but what is risky or deploys is never buried under the others
export function ordered(prs) {
  const weight = p => (p.draft ? 2 : needsYou(p) ? 0 : 1);
  return [...(prs || [])].sort((a, b) => weight(a) - weight(b) || String(b.updated).localeCompare(String(a.updated)));
}

// /api/prs "errors": the projects that could not be read (a name, or {project|alias}) -> one short line, or ""
export function failedLine(errors) {
  const names = (errors || []).map(e => (typeof e === "string" ? e : e?.alias || e?.project || "")).filter(Boolean);
  return names.length ? `Could not read PRs of: ${[...new Set(names)].join(", ")}` : "";
}
