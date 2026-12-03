// muesli.app: the Mac shell around muesli's Python core (client/src/muesli_win).
// `muesli tap` is the system-audio helper Python starts per recording;
// with no argument this is the app: window, menu bar, notifications,
// shortcuts, with Python as its child. Design:
// docs/superpowers/specs/2026-11-22-muesli-mac-design.md
import AppKit

signal(SIGPIPE, SIG_IGN)     // a write to a closed pipe is an error to handle, not a crash

if CommandLine.arguments.count > 1 && CommandLine.arguments[1] == "transcribe" {
    TranscribeMain.run(args: Array(CommandLine.arguments.dropFirst(2)))
} else if CommandLine.arguments.count > 1 && CommandLine.arguments[1] == "tap" {
    if #available(macOS 14.2, *) {
        TapMain.run()
    } else {
        TapMain.writeHeader(["error": "recording the call's sound needs macOS 14.2 or later"])
        exit(2)
    }
} else {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    app.run()
}
