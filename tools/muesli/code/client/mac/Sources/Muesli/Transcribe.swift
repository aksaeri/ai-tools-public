import FluidAudio
import Foundation

/// `muesli transcribe <audio> [--diarize]`: local mode's speech-to-text, run by the
/// Mac's own muesli server (server/muesli_server/localstt.py) for recordings kept on
/// the Mac. Parakeet TDT v2 for the words and FluidAudio's offline diarization
/// (pyannote community-1) for who spoke, both on the Neural Engine. Nothing leaves
/// the machine; the models download once (about 600 MB) into Application Support.
///
/// stdout: {"tokens": [{"text": " word", "start_ms", "end_ms", "speaker"?}]}, Soniox's
/// shape, a leading space marking each word. "speaker" ("1", "2", … in order of first
/// appearance) only with --diarize. On failure: a reason on stderr and a non-zero exit.
enum TranscribeMain {
    static func run(args: [String]) -> Never {
        guard let path = args.first(where: { !$0.hasPrefix("--") }) else {
            fail("usage: muesli transcribe <audio file> [--diarize]", code: 2)
        }
        let url = URL(fileURLWithPath: path)
        let diarize = args.contains("--diarize")
        // stdout is for the JSON alone: Core ML and FluidAudio can print notices on it
        // ("E5RT encountered an STL exception"), so point fd 1 at stderr and keep
        // a private copy of the real stdout for the answer.
        let answer = FileHandle(fileDescriptor: dup(1), closeOnDealloc: true)
        dup2(2, 1)
        Task {
            do {
                let tokens = try await transcribe(url, diarize: diarize)
                let data = try JSONSerialization.data(withJSONObject: ["tokens": tokens])
                answer.write(data)
                answer.write("\n".data(using: .utf8)!)
                exit(0)
            } catch {
                fail("\(error)", code: 1)
            }
        }
        dispatchMain()
    }

    static func fail(_ msg: String, code: Int32) -> Never {
        FileHandle.standardError.write("muesli transcribe: \(msg)\n".data(using: .utf8)!)
        exit(code)
    }

    static func note(_ msg: String) {
        FileHandle.standardError.write("muesli transcribe: \(msg)\n".data(using: .utf8)!)
    }

    static func transcribe(_ url: URL, diarize: Bool) async throws -> [[String: Any]] {
        let t0 = Date()
        let models = try await AsrModels.downloadAndLoad(version: .v2)
        let asr = AsrManager()
        try await asr.loadModels(models)
        var state = try TdtDecoderState(decoderLayers: await asr.decoderLayerCount)
        let result = try await asr.transcribe(url, decoderState: &state)
        let words = buildWordTimings(from: result.tokenTimings ?? [])
        note("\(words.count) words in \(String(format: "%.1f", Date().timeIntervalSince(t0))) s")

        var segments: [(start: Double, end: Double, id: String)] = []
        if diarize && !words.isEmpty {
            // A failure here must never cost the words: FluidAudio throws when it finds no speech
            // to embed (a call track with only a notification sound, say). Then everyone is "1".
            do {
                let t1 = Date()
                let manager = OfflineDiarizerManager(config: OfflineDiarizerConfig(segmentation: .community))
                manager.initialize(models: try await OfflineDiarizerModels.load())
                let d = try await manager.process(url)
                var ids: [String: String] = [:]
                for s in d.segments.sorted(by: { $0.startTimeSeconds < $1.startTimeSeconds }) {
                    if ids[s.speakerId] == nil { ids[s.speakerId] = String(ids.count + 1) }
                    segments.append((Double(s.startTimeSeconds), Double(s.endTimeSeconds), ids[s.speakerId]!))
                }
                note("\(ids.count) speakers, \(segments.count) segments in \(String(format: "%.1f", Date().timeIntervalSince(t1))) s")
            } catch {
                note("speaker labelling failed (\(error)); one speaker for the whole track")
                segments = []
            }
        }

        return words.map { w in
            var tok: [String: Any] = ["text": " " + w.word,
                                      "start_ms": Int((w.startTime * 1000).rounded()),
                                      "end_ms": Int((w.endTime * 1000).rounded())]
            if diarize {
                tok["speaker"] = speaker(start: w.startTime, end: w.endTime, in: segments)
            }
            return tok
        }
    }

    /// The segment overlapping the word most; with none, the nearest one; with no segments, "1".
    static func speaker(start: Double, end: Double, in segments: [(start: Double, end: Double, id: String)]) -> String {
        var best: (overlap: Double, id: String)? = nil
        for s in segments {
            let overlap = min(end, s.end) - max(start, s.start)
            if overlap > 0 && overlap > (best?.overlap ?? 0) { best = (overlap, s.id) }
        }
        if let b = best { return b.id }
        let mid = (start + end) / 2
        let nearest = segments.min(by: { distance(mid, $0) < distance(mid, $1) })
        return nearest?.id ?? "1"
    }

    static func distance(_ t: Double, _ s: (start: Double, end: Double, id: String)) -> Double {
        t < s.start ? s.start - t : (t > s.end ? t - s.end : 0)
    }
}
