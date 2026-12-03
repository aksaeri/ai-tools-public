import AppKit

/// "muesli settings": the two shortcuts, as on Windows. Click a box, press the
/// new shortcut; Save asks Python, which says whether it took.
final class ShortcutBox: NSView {
    var spec: String { didSet { needsDisplay = true } }
    var onChange: (() -> Void)?

    init(spec: String) {
        self.spec = spec
        super.init(frame: NSRect(x: 0, y: 0, width: 150, height: 24))
    }

    required init?(coder: NSCoder) { fatalError() }

    override var acceptsFirstResponder: Bool { true }
    override func becomeFirstResponder() -> Bool { needsDisplay = true; return true }
    override func resignFirstResponder() -> Bool { needsDisplay = true; return true }
    override func mouseDown(with event: NSEvent) { window?.makeFirstResponder(self) }

    override func draw(_ dirtyRect: NSRect) {
        let focused = window?.firstResponder === self
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 5, yRadius: 5)
        NSColor.textBackgroundColor.setFill()
        path.fill()
        (focused ? NSColor.controlAccentColor : NSColor.separatorColor).setStroke()
        path.lineWidth = focused ? 2 : 1
        path.stroke()
        let s = NSAttributedString(string: Hotkeys.display(spec),
                                   attributes: [.font: NSFont.systemFont(ofSize: 13), .foregroundColor: NSColor.labelColor])
        let size = s.size()
        s.draw(at: NSPoint(x: (bounds.width - size.width) / 2, y: (bounds.height - size.height) / 2))
    }

    private func take(_ event: NSEvent) -> Bool {
        let f = event.modifierFlags
        let bits = NSEventModifierFlagsBits(control: f.contains(.control), option: f.contains(.option),
                                            shift: f.contains(.shift), command: f.contains(.command))
        guard let s = Hotkeys.spec(keyCode: event.keyCode, flags: bits) else { return false }
        spec = s
        onChange?()
        return true
    }

    private static let passKeys: Set<UInt16> = [36, 76, 53]       // Return, Enter, Escape: Save / Cancel

    override func keyDown(with event: NSEvent) {
        if ShortcutBox.passKeys.contains(event.keyCode) {
            window?.makeFirstResponder(nil)
            super.keyDown(with: event)
            return
        }
        if !take(event) { NSSound.beep() }
    }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        guard window?.firstResponder === self, event.type == .keyDown,
              !ShortcutBox.passKeys.contains(event.keyCode) else { return false }
        return take(event) || true                  // ⌘-combos land here; never let them reach a menu
    }
}

final class SettingsWindow: NSObject, NSWindowDelegate {
    var onSave: ((String, String) -> Void)?
    var onClosed: ((Bool) -> Void)?
    var onAction: ((String) -> Void)?       // "reset_pos", "log", "config"
    private let window: NSWindow
    private let record: ShortcutBox
    private let pause: ShortcutBox
    private let error = NSTextField(wrappingLabelWithString: "")
    private var reported = false

    init(record r: String, pause p: String) {
        record = ShortcutBox(spec: r)
        pause = ShortcutBox(spec: p)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 230), styleMask: [.titled, .closable],
                          backing: .buffered, defer: false)
        super.init()
        window.title = "muesli Settings"
        window.isReleasedWhenClosed = false
        window.level = .floating
        window.delegate = self

        let hint = NSTextField(labelWithString: "Click a box, then press the new shortcut.")
        hint.textColor = .secondaryLabelColor
        hint.font = .systemFont(ofSize: 12)
        error.textColor = .systemOrange
        error.font = .systemFont(ofSize: 12)
        let save = NSButton(title: "Save", target: self, action: #selector(saveClicked))
        save.keyEquivalent = "\r"
        let cancel = NSButton(title: "Cancel", target: self, action: #selector(cancelClicked))
        cancel.keyEquivalent = "\u{1b}"
        for b in [record, pause] { b.onChange = { [weak self] in self?.error.stringValue = "" } }

        let grid = NSGridView(views: [
            [NSTextField(labelWithString: "Record / stop"), record],
            [NSTextField(labelWithString: "Pause / resume"), pause],
        ])
        grid.rowSpacing = 8
        grid.columnSpacing = 12
        grid.column(at: 1).width = 150
        let tools = NSStackView(views: [
            NSButton(title: "Reset window position", target: self, action: #selector(resetClicked)),
            NSButton(title: "Open log", target: self, action: #selector(logClicked)),
            NSButton(title: "Open config file", target: self, action: #selector(configClicked)),
        ])
        tools.spacing = 8
        let buttons = NSStackView(views: [cancel, save])
        buttons.spacing = 8
        let stack = NSStackView(views: [hint, grid, error, tools, buttons])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 20, bottom: 16, right: 20)
        stack.setCustomSpacing(8, after: grid)
        buttons.setHuggingPriority(.defaultLow, for: .horizontal)
        stack.translatesAutoresizingMaskIntoConstraints = false
        let content = NSView()
        content.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            stack.topAnchor.constraint(equalTo: content.topAnchor),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            record.heightAnchor.constraint(equalToConstant: 24), record.widthAnchor.constraint(equalToConstant: 150),
            pause.heightAnchor.constraint(equalToConstant: 24), pause.widthAnchor.constraint(equalToConstant: 150),
            error.widthAnchor.constraint(lessThanOrEqualToConstant: 300),
        ])
        window.contentView = content
    }

    func present() {
        NSApp.activate(ignoringOtherApps: true)
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.orderFrontRegardless()   // macOS 14+ may decline to activate a menu bar app; show it anyway
        window.makeFirstResponder(nil)
    }

    func close() {
        window.close()
    }

    /// Python's answer to Save: nil closes the window, a message stays on it.
    func saveResult(error message: String?) {
        if let m = message, !m.isEmpty {
            error.stringValue = m
            return
        }
        finish(saved: true)
        window.close()
    }

    @objc private func resetClicked() { onAction?("reset_pos") }
    @objc private func logClicked() { onAction?("log") }
    @objc private func configClicked() { onAction?("config") }

    @objc private func saveClicked() {
        onSave?(record.spec, pause.spec)
    }

    @objc private func cancelClicked() {
        window.close()
    }

    func windowWillClose(_ notification: Notification) {
        finish(saved: false)
    }

    private func finish(saved: Bool) {
        if reported { return }
        reported = true
        onClosed?(saved)
    }
}
