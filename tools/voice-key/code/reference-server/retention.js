import fs from "node:fs";
import path from "node:path";

const SWEEPABLE = /\.(m4a|webm|ogg|wav|mp3|flac|json)$/i;

export function sweep(dir, days, now = Date.now()) {
  if (!days || days <= 0) return { deleted: 0, freedBytes: 0 };
  const cutoff = now - days * 86400_000;
  let deleted = 0, freedBytes = 0;
  for (const name of fs.readdirSync(dir)) {
    if (!SWEEPABLE.test(name)) continue;
    const p = path.join(dir, name);
    let st;
    try { st = fs.statSync(p); } catch { continue; }
    if (!st.isFile() || st.mtimeMs >= cutoff) continue;
    try {
      fs.unlinkSync(p);
      deleted++;
      freedBytes += st.size;
    } catch { /* another process won the race; not fatal */ }
  }
  return { deleted, freedBytes };
}

export function scheduleSweep(dir, days) {
  if (!days || days <= 0) {
    let reason;
    if (Number.isNaN(days)) reason = "VOICE_RETENTION_DAYS is not a valid number";
    else if (days === 0) reason = "VOICE_RETENTION_DAYS=0";
    else reason = `VOICE_RETENTION_DAYS is negative (${days})`;
    console.log(`retention: disabled (${reason})`);
    return;
  }

  console.log(`retention: deleting recordings older than ${days} days`);
  if (days < 1) {
    const hours = days * 24;
    const hoursStr = Number.isInteger(hours) ? String(hours) : hours.toFixed(1);
    console.log(`retention: WARNING — window is ${days} days (${hoursStr} hours); this will delete recent recordings`);
  }

  // Retention is housekeeping, not load-bearing: a sweep failure (e.g. the
  // directory becoming unreadable) must never take the service down. This
  // runs both at startup — before app.listen — and from the daily interval,
  // where an uncaught throw would otherwise kill the whole process.
  const run = () => {
    try {
      const { deleted, freedBytes } = sweep(dir, days);
      if (deleted) {
        console.log(`retention: removed ${deleted} files, freed ${Math.round(freedBytes / 1024)} KB`);
      }
    } catch (err) {
      console.error(`retention: sweep failed: ${err.message}`);
    }
  };
  run();
  setInterval(run, 86400_000).unref();
}
