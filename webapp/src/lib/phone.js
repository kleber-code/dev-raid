// Pure helpers of the "Connect a phone" panel (tests/phone.test.mjs).
export const TTL_MIN = 10;

/** "9:59" until the deadline (both in ms); "0:00" once it passed */
export function countdown(deadline, now) {
  const s = Math.max(0, Math.ceil((deadline - now) / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** unix seconds -> "10 Dec 2026, 14:05"; 0 or nothing -> "never" */
export function when(ts, timeZone) {
  if (!ts) return "never";
  return new Date(ts * 1000).toLocaleString("en-GB",
    { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone });
}

/** the first device of `devices` whose id is not in `known` (the phone that just used the code) */
export const newDevice = (known, devices) => devices.find(d => !known.includes(d.id));
