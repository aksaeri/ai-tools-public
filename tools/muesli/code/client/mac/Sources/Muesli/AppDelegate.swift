import AppKit
import AVFoundation

/// Starts Python, routes its messages to the pieces that draw or register
/// things, and sends their events back. Python makes every decision; this
/// side only shows and reports.
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var child: Child?
    private let widget = Widget()
    private let status = StatusMenu()
    private let notifier = Notifier()
    private let hotkeys = Hotkeys()
    private let audio = AudioDevices()
    private var settings: SettingsWindow?
    private var quitting = false
    private var terminateLater = false            // applicationShouldTerminate is waiting for Python

    func applicationDidFinishLaunching(_ notification: Notification) {
        trimLog()
        Log.write("muesli.app starting (\(Bundle.main.bundlePath))")
        guard let clientDir = clientDir() else {
            fatal("muesli.app doesn't know where the muesli client folder is. Build it with client/mac/build.sh.")
            return
        }
        let python = clientDir.appendingPathComponent(".venv/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            fatal("muesli's Python environment is missing (\(python.path)). Run client/mac/build.sh again.")
            return
        }
        let exe = Bundle.main.executablePath ?? CommandLine.arguments[0]
        let args = Array(CommandLine.arguments.dropFirst()).filter { $0 == "--dry-run" }
        let c = Child(python: python, clientDir: clientDir, exe: exe, args: args, log: Log.handle)
        c.onMessage = { [weak self] m in self?.handle(m) }
        c.onExit = { [weak self] code in self?.childExited(code) }
        child = c

        let send: ([String: Any]) -> Void = { [weak self] m in self?.child?.send(m) }
        widget.send = send
        status.send = send
        notifier.send = send
        hotkeys.send = send
        audio.onChange = { [weak self] in
            guard let self = self else { return }
            self.child?.send(self.audio.message())
        }
        notifier.setUp()
        hotkeys.installHandler()
        AVCaptureDevice.requestAccess(for: .audio) { granted in      // ask now, not mid-call
            Log.write("microphone permission: \(granted ? "granted" : "not granted")")
        }
        do {
            try c.start()
        } catch {
            fatal("muesli couldn't start Python: \(error.localizedDescription)")
            return
        }
        audio.start()
        c.send(audio.message())
        c.send(["t": "ready"])
    }

    // MARK: messages from Python

    private func handle(_ m: [String: Any]) {
        let t = m["t"] as? String ?? ""
        switch t {
        case "hello":
            Log.write("python says hello: \(m["version"] ?? "?")\((m["dry_run"] as? Bool ?? false) ? " (dry run)" : "")")
            // also after Python restarts itself in place (stuck audio): tell it the devices again
            child?.send(audio.message())
        case "show":
            widget.show(pos: m["pos"] as? [NSNumber])
        case "hide":
            widget.hide()
        case "move_home":
            widget.moveHome()
        case "render":
            if let model = m["m"] as? [String: Any] {
                widget.render(model, hasPeople: m["has_people"] as? Bool ?? false)
            }
        case "device_menu":
            widget.showDeviceMenu(m)
        case "suggestions":
            widget.showSuggestions(m)
        case "tray":
            status.update(m)
        case "notify":
            notifier.post(m)
        case "confirm":
            confirm(m)
        case "hotkeys":
            let specs = m["bind"] as? [String: String] ?? [:]
            let failed = hotkeys.bind(specs)
            child?.send(["t": "result", "id": m["id"] ?? NSNull(), "failed": failed])
        case "unbind_hotkeys":
            hotkeys.unbindAll()
        case "settings":
            openSettings(record: m["record"] as? String ?? "", pause: m["pause"] as? String ?? "")
        case "settings_result":
            settings?.saveResult(error: m["error"] as? String)
        case "alert":
            alert(m["text"] as? String ?? "")
        case "quit":
            quitting = true
        default:
            Log.write("unknown message from python: \(t)")
        }
    }

    private func confirm(_ m: [String: Any]) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.alertStyle = .warning
        a.messageText = m["text"] as? String ?? ""
        a.addButton(withTitle: "No")          // the first button is the default, as on Windows
        a.addButton(withTitle: "Yes")
        a.window.level = .floating
        let yes = a.runModal() == .alertSecondButtonReturn
        child?.send(["t": "result", "id": m["id"] ?? NSNull(), "yes": yes])
    }

    private func alert(_ text: String) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = "muesli"
        a.informativeText = text
        a.window.level = .floating
        a.runModal()
    }

    private func openSettings(record: String, pause: String) {
        settings?.close()
        let w = SettingsWindow(record: record, pause: pause)
        w.onSave = { [weak self] r, p in self?.child?.send(["t": "settings_save", "record": r, "pause": p]) }
        w.onAction = { [weak self] what in self?.child?.send(["t": "settings_action", "what": what]) }
        w.onClosed = { [weak self] saved in
            self?.child?.send(["t": "settings_closed", "saved": saved])
            self?.settings = nil
        }
        settings = w
        w.present()
    }

    // MARK: lifetime

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let c = child, c.process.isRunning else { return .terminateNow }
        quitting = true
        terminateLater = true
        c.send(["t": "quit"])                        // Python saves any recording, then exits
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) {
            if c.process.isRunning { c.process.terminate() }
        }
        return .terminateLater
    }

    private func childExited(_ code: Int32) {
        if NSApp.modalWindow != nil {               // an alert Python raised just before exiting: let it be read
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in self?.childExited(code) }
            return
        }
        Log.write("python exited with code \(code)")
        hotkeys.unbindAll()
        if terminateLater {
            NSApp.reply(toApplicationShouldTerminate: true)
            return
        }
        if quitting {
            NSApp.terminate(nil)
            return
        }
        if code != 0 {
            NSApp.activate(ignoringOtherApps: true)
            let a = NSAlert()
            a.alertStyle = .critical
            a.messageText = "muesli stopped unexpectedly"
            a.informativeText = "Python exited with code \(code). Any recording so far is kept and will upload next time muesli starts. Details are in the log."
            a.addButton(withTitle: "Quit")
            a.addButton(withTitle: "Open log")
            if a.runModal() == .alertSecondButtonReturn {
                NSWorkspace.shared.open(Log.url)
                NSWorkspace.shared.open(Log.dir.appendingPathComponent("muesli.log"))
            }
        }
        quitting = true
        NSApp.terminate(nil)
    }

    private func fatal(_ text: String) {
        Log.write(text)
        alert(text)
        quitting = true
        NSApp.terminate(nil)
    }

    private func clientDir() -> URL? {
        guard let url = Bundle.main.url(forResource: "client-dir", withExtension: "txt"),
              let s = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        let path = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return path.isEmpty ? nil : URL(fileURLWithPath: path, isDirectory: true)
    }

    private func trimLog() {
        let path = Log.url.path
        if let attrs = try? FileManager.default.attributesOfItem(atPath: path),
           let size = attrs[.size] as? NSNumber, size.intValue > 5_000_000 {
            try? FileManager.default.removeItem(atPath: Log.dir.appendingPathComponent("host.old.log").path)
            try? FileManager.default.moveItem(atPath: path, toPath: Log.dir.appendingPathComponent("host.old.log").path)
        }
    }
}
