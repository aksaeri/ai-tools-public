import express from "express";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import "dotenv/config";
import {
  buildCleanupPrompt,
  judgeCleanup,
  normaliseLayout,
  sttBiasPrompt,
  cleanupTemperature,
  hasPromptEcho,
  stripPromptEcho,
  knownHallucination,
  normaliseTypography,
} from "./prompts.js";
import { scheduleSweep } from "./retention.js";
import { hostGuard, transcribeGuard, cleanDeviceInfo, createGate } from "./lib/guard.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const PORT = Number(process.env.VOICE_PORT || 8093);
const HOST = process.env.VOICE_HOST || "127.0.0.1";
const RECORDINGS_DIR = process.env.VOICE_RECORDINGS_DIR
  || path.join(__dirname, "recordings");
fs.mkdirSync(RECORDINGS_DIR, { recursive: true });

const RETENTION_DAYS = Number(process.env.VOICE_RETENTION_DAYS ?? 30);
const KEEP_AUDIO = process.env.VOICE_KEEP_AUDIO !== "0";
scheduleSweep(RECORDINGS_DIR, RETENTION_DAYS);
// Any OpenAI-compatible server: Groq by default. VOICE_STT_BASE and
// VOICE_CHAT_BASE split Whisper and the cleanup model, for example a
// local Whisper server plus a hosted or local chat model.
const GROQ_BASE = process.env.VOICE_GROQ_BASE || "https://api.groq.com/openai/v1";
const GROQ_STT_URL = `${process.env.VOICE_STT_BASE || GROQ_BASE}/audio/transcriptions`;
const GROQ_CHAT_URL = `${process.env.VOICE_CHAT_BASE || GROQ_BASE}/chat/completions`;
const STT_MODEL = process.env.VOICE_STT_MODEL || "whisper-large-v3-turbo";
// Groq decommissioned llama-3.3-70b-versatile on 2026-08-16 and pulled every
// Llama model with it, one day past the announced date. Replacements were
// measured on the real prompt at both temperatures and scored against the
// 16-clip corpus (tools/replay.mjs): gpt-oss-20b was the only one that keeps
// cleanup under half a second without collapsing on the fmt=1 command list.
// Both settings are env-overridable so the next forced swap is a restart, not
// an edit-commit-deploy while the keyboard emits raw transcript.
const CLEANUP_MODEL = process.env.VOICE_CLEANUP_MODEL || "openai/gpt-oss-20b";

// gpt-oss reasons before answering, and left to itself it reasons its way into
// rewriting rather than cleaning: at the default effort it scored 44% on
// formatting recall, 83% on the false-positive traps and 0% on the control, and
// returned empty completions on long input. At "low" it scores 78/100/100 and
// runs twice as fast.
//
// Only the gpt-oss family accepts this parameter — the llama models rejected it
// with HTTP 400 — so set VOICE_CLEANUP_REASONING_EFFORT="" when pointing
// VOICE_CLEANUP_MODEL at a non-reasoning model. `??` not `||`, so an explicit
// empty string survives to mean "omit the parameter" rather than falling back.
const CLEANUP_REASONING_EFFORT =
  process.env.VOICE_CLEANUP_REASONING_EFFORT ?? "low";

// Room for gpt-oss's reasoning plus the answer. Groq's default of 2,048
// tokens ran out on long or filler-heavy clips: empty answers, and 30-60 min
// recordings cut off after about 1,700 words. A typical clip uses ~400.
const CLEANUP_MAX_TOKENS = Number(process.env.VOICE_CLEANUP_MAX_TOKENS || 8192);

// Spoken formatting ("comma", "new paragraph" said aloud) is off unless this
// is set: the user never used it (2026-10-20), and it is the only reason
// Whisper gets a prompt, which it recites into noisy clips. With it off, a
// client's fmt=1 gets the plain cleanup and Whisper gets no prompt.
const SPOKEN_FORMATTING = process.env.VOICE_SPOKEN_FORMATTING === "1";

const GROQ_API_KEY = process.env.GROQ_API_KEY;
if (!GROQ_API_KEY) {
  console.error("missing GROQ_API_KEY (set it in the environment or a .env file; any value if both servers are local)");
  process.exit(1);
}


function extForMime(mime) {
  if (!mime) return "webm";
  if (mime.includes("webm")) return "webm";
  if (mime.includes("ogg")) return "ogg";
  if (mime.includes("mp4") || mime.includes("m4a") || mime.includes("aac")) return "m4a";
  if (mime.includes("wav")) return "wav";
  if (mime.includes("flac")) return "flac";
  if (mime.includes("mpeg") || mime.includes("mp3")) return "mp3";
  return "webm";
}

/**
 * Write the clip to disk before anything that can fail.
 *
 * The audio is the only part of a request that cannot be regenerated. Until
 * 2026-08-29 persistence ran after transcription and cleanup had both
 * succeeded, so when Groq returned 500 that day the recording went with it —
 * discarded in the one case where it was the last surviving copy. The defect
 * was ordering, not error handling, so the fix is ordering too.
 *
 * Failing to save is logged but never fatal: a full disk should cost the
 * debugging copy, not the transcript the user is waiting on.
 */
function persistAudio(id, ext, buf) {
  if (!KEEP_AUDIO) return null;
  try {
    const p = path.join(RECORDINGS_DIR, `${id}.${ext}`);
    fs.writeFileSync(p, buf);
    return p;
  } catch (err) {
    console.error(
      `[${new Date().toISOString()}] ${id} could not save audio: ${err.message}`,
    );
    return null;
  }
}

function persistMeta(id, doc) {
  try {
    fs.writeFileSync(
      path.join(RECORDINGS_DIR, `${id}.json`),
      JSON.stringify(doc, null, 2),
    );
  } catch (err) {
    console.error(
      `[${new Date().toISOString()}] persist failed for ${id}: ${err.message}`,
    );
  }
}

/** One Whisper request for [buf]. [prompt] null sends none. */
function sttRequest(buf, ext, contentType, prompt) {
  const fd = new FormData();
  fd.append("file", new Blob([buf], { type: contentType }), `clip.${ext}`);
  fd.append("model", STT_MODEL);
  fd.append("language", "en");
  fd.append("response_format", "json");
  if (prompt) fd.append("prompt", prompt);
  return fetch(GROQ_STT_URL, {
    method: "POST",
    headers: { Authorization: `Bearer ${GROQ_API_KEY}` },
    body: fd,
  });
}

/**
 * Whisper recited its prompt instead of transcribing (see hasPromptEcho in
 * prompts.js). Re-run the clip once with no prompt: on 2026-09-29 that gave
 * back the two sentences the recital had replaced. If the re-run fails, is
 * empty or recites too, cut the recited sentences out instead, which cannot
 * restore replaced words but keeps the recital out of the user's text field.
 * Never throws: this is a repair, and a failed repair must not fail the request.
 */
// One cleanup call, judged: { text, warning }, with text "" when unusable.
async function cleanupOnce(raw, fmt) {
  try {
    const chatRes = await fetch(GROQ_CHAT_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${GROQ_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: CLEANUP_MODEL,
        temperature: cleanupTemperature(fmt),
        max_completion_tokens: CLEANUP_MAX_TOKENS,
        ...(CLEANUP_REASONING_EFFORT
          ? { reasoning_effort: CLEANUP_REASONING_EFFORT }
          : {}),
        messages: [{ role: "user", content: buildCleanupPrompt(raw, fmt) }],
      }),
    });
    if (!chatRes.ok) return { text: "", warning: `cleanup http ${chatRes.status}` };
    const chatJson = await chatRes.json();
    const choice = chatJson.choices?.[0];
    return judgeCleanup(raw, choice?.message?.content || "", choice?.finish_reason);
  } catch (err) {
    return { text: "", warning: `cleanup failed: ${err.message}` };
  }
}

async function recoverFromPromptEcho(raw, prompt, buf, ext, contentType) {
  const strip = (why) => ({
    raw: stripPromptEcho(raw, prompt),
    note: `prompt echo: ${why}; recited sentences stripped`,
  });
  try {
    const r = await sttRequest(buf, ext, contentType, null);
    if (!r.ok) return strip(`re-run failed (HTTP ${r.status})`);
    const text = ((await r.json()).text || "").trim();
    if (!text || hasPromptEcho(text, prompt)) return strip("re-run also unusable");
    return { raw: text, note: "prompt echo: re-transcribed without the prompt" };
  } catch (err) {
    return strip(`re-run failed (${err.message})`);
  }
}

const app = express();

// A web page open in a browser on this computer (or your private network)
// can send requests here. Refuse Host names that could be DNS-rebinding
// targets; extra names go in VOICE_ALLOWED_HOSTS (comma-separated).
app.use(hostGuard((process.env.VOICE_ALLOWED_HOSTS || "").split(",").map((h) => h.trim()).filter(Boolean)));
// A few transcriptions at a time; the rest wait, then 429.
const transcribeGate = createGate({ concurrent: 4, queue: 32 });

app.use(express.static(path.join(__dirname, "public"), { extensions: ["html"] }));
app.use(
  "/transcribe",
  // Audio only and same site only: a web page can't post here without
  // the browser asking first.
  transcribeGuard(),
  (req, res, next) => {
    transcribeGate
      .run(() => new Promise((done) => { res.on("close", done); next(); }))
      .catch((err) => {
        if (err.code !== "busy") throw err;
        res.status(429).json({ error: "busy, try again shortly" });
      });
  },
  express.raw({ type: () => true, limit: "50mb" }),
);

app.post("/transcribe", async (req, res) => {
  const buf = req.body;
  if (!Buffer.isBuffer(buf) || buf.length === 0) {
    // No id and nothing to keep — the client sent no audio at all. Logged so a
    // keyboard failing this way is visible, but deliberately writes no sidecar.
    console.error(`[${new Date().toISOString()}] rejected empty body`);
    return res.status(400).json({ error: "empty body" });
  }
  const contentType = req.headers["content-type"] || "audio/webm";
  const ext = extForMime(contentType);

  const skipCleanup = req.query.raw === "1";
  // raw=1 means no LLM call at all, so formatting cannot apply.
  const fmtRequested = req.query.fmt === "1";
  const fmt = SPOKEN_FORMATTING && !skipCleanup && fmtRequested;

  // Only a short single-line label is kept, so a client can't forge log lines.
  const deviceInfo = cleanDeviceInfo(req.headers["x-device-info"]);

  // Identity and the audio itself are established up front, so every exit
  // below — success or failure — refers to a clip that is already on disk.
  const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  const id = `${stamp}_${Math.random().toString(36).slice(2, 8)}`;
  const savedPath = persistAudio(id, ext, buf);

  const ua = req.headers["user-agent"] || null;

  // Every failure path logs and leaves a sidecar. Before this the server wrote
  // a line only on success, so a failed request left no trace at all and the
  // 2026-08-29 outage had to be reproduced live to find out what it had been.
  const failed = (status, message) => {
    console.error(
      `[${new Date().toISOString()}] ${id} FAILED ${status}: ${message}` +
        (savedPath ? ` audio=${path.basename(savedPath)}` : " (audio NOT saved)"),
    );
    persistMeta(id, {
      id,
      stamp,
      content_type: contentType,
      bytes: buf.length,
      ua,
      device: deviceInfo,
      error: message,
      http_status: status,
    });
    return res.status(status).json({ error: message });
  };

  const sttStart = Date.now();
  const bias = sttBiasPrompt(fmt);

  let sttRes;
  try {
    sttRes = await sttRequest(buf, ext, contentType, bias);
  } catch (err) {
    return failed(502, `groq stt fetch failed: ${err.message}`);
  }

  if (!sttRes.ok) {
    const detail = await sttRes.text().catch(() => `<no body> (${sttRes.status})`);
    return failed(sttRes.status, `stt: ${detail.slice(0, 2000)}`);
  }

  const sttJson = await sttRes.json();
  let raw = (sttJson.text || "").trim();
  let sttRetry = null;
  if (hasPromptEcho(raw, bias)) {
    ({ raw, note: sttRetry } = await recoverFromPromptEcho(raw, bias, buf, ext, contentType));
    console.warn(`[${new Date().toISOString()}] ${id} ${sttRetry}`);
  }
  // After the echo repair: a re-run of a silent clip often comes back ".".
  const sttDropped = knownHallucination(raw);
  if (sttDropped) {
    raw = "";
    console.warn(`[${new Date().toISOString()}] ${id} near-silence phrase dropped: ${JSON.stringify(sttDropped)}`);
  }
  const sttElapsed = (Date.now() - sttStart) / 1000;

  let cleaned = raw;
  let cleanupElapsed = 0;
  let cleanupWarning = null;

  if (raw && !skipCleanup) {
    const cleanupStart = Date.now();
    // One retry, then Whisper's own text: a failed cleanup must never paste
    // nothing or half of what was said.
    let lastWarning = null;
    let usable = false;
    for (let attempt = 1; attempt <= 2 && !usable; attempt++) {
      const judged = await cleanupOnce(raw, fmt);
      if (judged.text) {
        cleaned = normaliseTypography(judged.text);
        if (!fmt) cleaned = normaliseLayout(cleaned, raw.split(/\s+/).filter(Boolean).length);
        const retried = attempt > 1 ? `retried after: ${lastWarning}` : null;
        cleanupWarning = [judged.warning, retried].filter(Boolean).join("; ") || null;
        usable = true;
      } else {
        lastWarning = judged.warning;
      }
    }
    if (!usable) cleanupWarning = `${lastWarning}; used raw after a retry`;
    cleanupElapsed = (Date.now() - cleanupStart) / 1000;
  }

  // The audio is already on disk; this completes the record with the transcript.
  persistMeta(id, {
    id,
    stamp,
    content_type: contentType,
    bytes: buf.length,
    ua,
    device: deviceInfo,
    raw,
    cleaned,
    fmt,
    fmt_requested: fmtRequested,
    stt_model: STT_MODEL,
    cleanup_model: skipCleanup ? null : CLEANUP_MODEL,
    stt_s: sttElapsed,
    cleanup_s: cleanupElapsed,
    cleanup_warning: cleanupWarning,
    stt_retry: sttRetry,
    stt_dropped: sttDropped,
  });

  const deviceTag = deviceInfo?.label ? ` mic="${deviceInfo.label}"` : "";
  console.log(
    `[${new Date().toISOString()}] ${id} stt ${buf.length}B ${sttElapsed.toFixed(2)}s -> ${raw.length}ch; cleanup ${cleanupElapsed.toFixed(2)}s -> ${cleaned.length}ch${cleanupWarning ? ` (${cleanupWarning})` : ""}${deviceTag}${savedPath ? ` saved=${path.basename(savedPath)}` : " (NOT SAVED)"}`,
  );

  res.json({
    id,
    raw,
    cleaned,
    fmt,
    bytes: buf.length,
    stt_s: sttElapsed,
    cleanup_s: cleanupElapsed,
    cleanup_warning: cleanupWarning,
  });
});

app.get("/healthz", (_req, res) => res.json({ ok: true }));

app.listen(PORT, HOST, () => {
  console.log(`voice-notes listening on http://${HOST}:${PORT}`);
  console.log(
    `cleanup: ${CLEANUP_MODEL}` +
      (CLEANUP_REASONING_EFFORT
        ? ` (reasoning_effort=${CLEANUP_REASONING_EFFORT})`
        : " (no reasoning_effort)"),
  );
});
