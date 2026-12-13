// How contained a report is, as the launcher's chips say it (luna/ChatFormat.containment): SAFE nothing to do,
// EUCLID look at it, KETER it needs you. "" = a running or unknown state, which keeps the plain badge.
const CLASS = {
  SAFE: ["done", "completed", "live", "ok", "allowed", "deployed"],
  EUCLID: ["partial", "ready to test", "interrupted", "stalled"],
  KETER: ["blocked", "failed", "denied", "need-decision"],
};
export const containment = status =>
  Object.keys(CLASS).find(k => CLASS[k].includes(String(status || "").toLowerCase())) || "";
