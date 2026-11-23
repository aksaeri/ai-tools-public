// Request guards for a server with no login of its own (security review,
// 2026-11-23). Reaching it still takes this computer or the private network,
// but a web page open in a browser on either can send requests to it:
//
// - DNS rebinding: a hostile page points its own domain at this machine and
//   reads the replies. Only Host names an outsider can't point here pass.
// - Blind cross-site POSTs: a page may send text/plain, form or multipart
//   bodies (or none) without asking first. Real clients send audio, so those
//   types are refused, as is any Origin that isn't this server's own.
// - Floods: transcriptions run a few at a time; the rest wait their turn,
//   and only past a queue does the caller hear "busy" (429, which every
//   client already retries).

const FORM_TYPES = new Set(["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"]);

function hostname(host) {
  if (typeof host !== "string" || !host.trim()) return null;
  const h = host.trim().toLowerCase();
  if (h.startsWith("[")) return h.slice(1, h.indexOf("]"));   // [::1]:port
  return h.replace(/:\d+$/, "");
}

/** True for a Host an attacker can't make resolve here. */
export function hostAllowed(host, extra = []) {
  const h = hostname(host);
  if (!h) return false;
  if (h === "localhost") return true;
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(h) || h.includes(":")) return true;   // IPv4 or IPv6 literal
  if (!h.includes(".")) return true;                  // a single-label name (private DNS)
  if (h.endsWith(".ts.net")) return true;              // Tailscale's own names
  return extra.some((e) => e && e.toLowerCase() === h);
}

/** True for a body type a web page can't send without a preflight. */
export function contentTypeAllowed(type) {
  if (typeof type !== "string") return false;
  const essence = type.split(";")[0].trim().toLowerCase();
  return essence !== "" && !FORM_TYPES.has(essence);
}

/** No Origin (a native client) or this server's own. */
export function sameOrigin(origin, host) {
  if (origin === undefined) return true;
  try {
    const o = new URL(origin);
    return o.host.toLowerCase() === String(host || "").toLowerCase();
  } catch {
    return false;
  }
}

/** X-Device-Info, reduced to a short single-line label. */
export function cleanDeviceInfo(header) {
  if (!header) return null;
  let parsed;
  try {
    parsed = JSON.parse(decodeURIComponent(header));
  } catch {
    return { label: "(unparseable header)" };
  }
  if (typeof parsed?.label !== "string") return {};
  const label = parsed.label.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 100);
  return { label };
}

/** A few at a time; [queue] more wait; past that, an error with code "busy". */
export function createGate({ concurrent = 4, queue = 32 } = {}) {
  let active = 0;
  const waiting = [];
  const next = () => {
    if (active >= concurrent || !waiting.length) return;
    active++;
    waiting.shift()();
  };
  return {
    run(job) {
      if (active >= concurrent && waiting.length >= queue) {
        const err = new Error("busy");
        err.code = "busy";
        return Promise.reject(err);
      }
      return new Promise((resolve, reject) => {
        waiting.push(() => {
          Promise.resolve().then(job).then(resolve, reject).finally(() => { active--; next(); });
        });
        next();
      });
    },
  };
}

/** Express middleware: refuse a Host that could be a rebinding target. */
export function hostGuard(extra = []) {
  return (req, res, next) => {
    if (hostAllowed(req.headers.host, extra)) return next();
    return res.status(421).json({ error: "unknown host" });
  };
}

/** Express middleware for the dictation route: audio only, same site only. */
export function transcribeGuard() {
  return (req, res, next) => {
    if (!contentTypeAllowed(req.headers["content-type"])) {
      return res.status(415).json({ error: "send the recording with an audio content type" });
    }
    if (!sameOrigin(req.headers.origin, req.headers.host)) {
      return res.status(403).json({ error: "cross-site request refused" });
    }
    return next();
  };
}
