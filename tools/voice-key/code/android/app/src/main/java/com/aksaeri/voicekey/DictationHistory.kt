package com.aksaeri.voicekey

import java.io.File

/**
 * The last few dictations and what became of each, readable from Settings.
 *
 * Exists because recovery on the dot is one slot: the ring means "the last
 * dictation left something to recover", and each new outcome replaces it.
 * With Tailscale off, several recordings in a row can fail to send, and before
 * this only the newest was retrievable; the rest were pruned from the cache as
 * newer clips arrived (2026-09-28). This keeps the last
 * [MAX_ENTRIES] outcomes, and it protects the audio of the newest
 * [MAX_FAILED_CLIPS] failed ones from the prune, so Settings can retry them.
 *
 * Keyed by clip filename, which is unique per recording: a retry of a failed
 * clip updates its own row rather than adding one.
 *
 * Same storage shape as [StatusLog]: tab-separated lines in filesDir, escaped,
 * not JSON (org.json is a stub on the JVM test classpath). Main-thread writes
 * only, like the status log; the file is at most ten short lines.
 */
internal object DictationHistory {
    const val FILE_NAME = "dictations.tsv"
    const val MAX_ENTRIES = 10
    const val MAX_FAILED_CLIPS = 5

    enum class Status {
        /** Transcribed and committed into a field. */
        SENT,

        /** Transcribed, but held because the field had changed or was gone. */
        HELD,

        /** Transcription failed; the clip is kept for a retry. */
        FAILED,
    }

    data class Entry(val ts: Long, val clip: String, val status: Status, val text: String, val source: String)

    /** [list] with [e] in place of any entry for the same clip, or appended, trimmed to the newest [max]. */
    fun upsert(list: List<Entry>, e: Entry, max: Int = MAX_ENTRIES): List<Entry> {
        val i = list.indexOfFirst { it.clip == e.clip }
        val out = if (i >= 0) list.toMutableList().also { it[i] = e } else list + e
        return out.takeLast(max)
    }

    /** Clip filenames the cache prune must keep: the newest [max] failed entries. */
    fun protectedClips(list: List<Entry>, max: Int = MAX_FAILED_CLIPS): Set<String> =
        list.filter { it.status == Status.FAILED }.takeLast(max).map { it.clip }.toSet()

    fun encode(e: Entry): String =
        listOf(e.ts.toString(), tsvEscape(e.clip), e.status.name, tsvEscape(e.source), tsvEscape(e.text))
            .joinToString("\t")

    fun decode(line: String): Entry? {
        val f = line.split('\t')
        if (f.size != 5) return null
        val ts = f[0].toLongOrNull() ?: return null
        val status = Status.values().firstOrNull { it.name == f[2] } ?: return null
        return Entry(ts, tsvUnescape(f[1]), status, tsvUnescape(f[4]), tsvUnescape(f[3]))
    }

    /** All decodable entries, oldest first. Missing or unreadable file → empty. */
    fun readAll(dir: File): List<Entry> {
        val f = File(dir, FILE_NAME)
        if (!f.exists()) return emptyList()
        return try { f.readLines().mapNotNull(::decode) } catch (_: Exception) { emptyList() }
    }

    /** Record [e], replacing any earlier outcome for the same clip. Never throws. */
    fun record(dir: File, e: Entry) {
        try {
            val list = upsert(readAll(dir), e)
            File(dir, FILE_NAME).writeText(list.joinToString("\n") { encode(it) } + "\n")
        } catch (_: Exception) {
            // Like the status log: losing a history line must never cost a dictation.
        }
    }
}
