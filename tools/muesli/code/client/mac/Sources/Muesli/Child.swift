import Foundation

/// The Python process (`.venv/bin/python -m muesli_win`), and JSON lines to
/// and from it over its stdin/stdout. Its stderr goes to host.log.
final class Child {
    let process = Process()
    private let toChild = Pipe()
    private let fromChild = Pipe()
    private var buffer = Data()
    var onMessage: (([String: Any]) -> Void)?
    var onExit: ((Int32) -> Void)?

    init(python: URL, clientDir: URL, exe: String, args: [String], log: FileHandle) {
        process.executableURL = python
        // -I: isolated (no PYTHON* variables, no user site-packages, no script or current
        // folder on sys.path); -u: unbuffered, since -I ignores PYTHONUNBUFFERED. The app holds
        // the microphone and system-audio permissions, so Python gets only what it needs.
        process.arguments = ["-I", "-u", "-m", "muesli_win"] + args
        process.currentDirectoryURL = clientDir
        let inherited = ProcessInfo.processInfo.environment
        var env: [String: String] = ["MUESLI_EXE": exe]
        for key in ["HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE",
                    "MUESLI_HOME", "MUESLI_DATA"] {
            if let v = inherited[key] { env[key] = v }
        }
        process.environment = env
        process.standardInput = toChild
        process.standardOutput = fromChild
        process.standardError = log
        process.terminationHandler = { [weak self] p in
            let code = p.terminationStatus
            DispatchQueue.main.async { self?.onExit?(code) }
        }
        fromChild.fileHandleForReading.readabilityHandler = { [weak self] fh in
            let d = fh.availableData
            DispatchQueue.main.async { self?.received(d) }
        }
    }

    func start() throws {
        try process.run()
    }

    private func received(_ d: Data) {
        if d.isEmpty {                                  // EOF: the child closed its stdout
            fromChild.fileHandleForReading.readabilityHandler = nil
            return
        }
        buffer.append(d)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer.subdata(in: buffer.startIndex..<nl)
            buffer.removeSubrange(buffer.startIndex...nl)
            guard !line.isEmpty else { continue }
            if let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any] {
                onMessage?(obj)
            } else {
                Log.write("child sent a line that isn't JSON: \(String(decoding: line.prefix(200), as: UTF8.self))")
            }
        }
    }

    func send(_ msg: [String: Any]) {
        guard process.isRunning, JSONSerialization.isValidJSONObject(msg),
              var d = try? JSONSerialization.data(withJSONObject: msg) else { return }
        d.append(0x0A)
        do {
            try toChild.fileHandleForWriting.write(contentsOf: d)
        } catch {
            Log.write("write to child failed: \(error)")
        }
    }
}

/// host.log in muesli's folder: this app's own notes, plus Python's stderr.
enum Log {
    static let dir: URL = {
        let d = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/muesli", isDirectory: true)
        try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
        return d
    }()
    static let url = dir.appendingPathComponent("host.log")
    static let handle: FileHandle = {
        if !FileManager.default.fileExists(atPath: url.path) {
            FileManager.default.createFile(atPath: url.path, contents: nil)
        }
        let h = (try? FileHandle(forWritingTo: url)) ?? FileHandle.standardError
        _ = try? h.seekToEnd()
        return h
    }()

    static func write(_ s: String) {
        let stamp = ISO8601DateFormatter().string(from: Date())
        if let d = "[\(stamp)] host: \(s)\n".data(using: .utf8) {
            try? handle.write(contentsOf: d)
        }
    }
}
