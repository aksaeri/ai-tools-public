import AppKit

// The recording window: the Windows widget's layout point for point (240 x 116,
// with the Mac design shared with Voice Key: system red, green meters, 10 pt corners,
// the same rows, sizes and colours), drawn in AppKit. It floats over every
// Space, full-screen calls included, and never activates muesli: only the
// name box takes the keyboard, and only while it's being typed in.

let BASE_W: CGFloat = 240, BASE_H: CGFloat = 116
let POP_W: CGFloat = 230, ROW_H: CGFloat = 28

struct Palette {
    let bg, fg, muted, acc, track, amb, btn, border, stop, stopfg, paus, sel, meter: NSColor
}

extension NSColor {
    convenience init(hex: String) {
        var v: UInt64 = 0
        Scanner(string: String(hex.dropFirst())).scanHexInt64(&v)
        self.init(srgbRed: CGFloat((v >> 16) & 0xff) / 255, green: CGFloat((v >> 8) & 0xff) / 255,
                  blue: CGFloat(v & 0xff) / 255, alpha: 1)
    }
}

let LIGHT = Palette(bg: NSColor(hex: "#f9f9f9"), fg: NSColor(hex: "#1a1a1a"), muted: NSColor(hex: "#5f5f5f"),
                    acc: NSColor(hex: "#005fb8"), track: NSColor(hex: "#e1e1e1"), amb: NSColor(hex: "#8a5300"),
                    btn: NSColor(hex: "#fbfbfb"), border: NSColor(hex: "#e5e5e5"), stop: NSColor(hex: "#FF3B30"),
                    stopfg: NSColor(hex: "#ffffff"), paus: NSColor(hex: "#2f6fde"), sel: NSColor(hex: "#e8e8e8"),
                    meter: NSColor(hex: "#34C759"))
let DARK = Palette(bg: NSColor(hex: "#2c2c2c"), fg: NSColor(hex: "#ffffff"), muted: NSColor(hex: "#c5c5c5"),
                   acc: NSColor(hex: "#60cdff"), track: NSColor(hex: "#474747"), amb: NSColor(hex: "#fce100"),
                   btn: NSColor(hex: "#373737"), border: NSColor(hex: "#3d3d3d"), stop: NSColor(hex: "#FF453A"),
                   stopfg: NSColor(hex: "#ffffff"), paus: NSColor(hex: "#7fb0ff"), sel: NSColor(hex: "#3d3d3d"),
                   meter: NSColor(hex: "#30D158"))

func isDark() -> Bool {
    NSApp.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
}

func currentPalette() -> Palette {
    isDark() ? DARK : LIGHT
}

/// A recording kept on the Mac (local mode): the window's background and border only, no
/// label. The same pair as Voice Key's on-device mode, so the colour means "private" in both.
let PRIVATE_LIGHT = (bg: NSColor(hex: "#D9CCF5"), border: NSColor(hex: "#9F86D9"))
let PRIVATE_DARK = (bg: NSColor(hex: "#3D2E6B"), border: NSColor(hex: "#7A63C4"))

func font(_ size: CGFloat, bold: Bool = false) -> NSFont {
    NSFont.systemFont(ofSize: size, weight: bold ? .semibold : .regular)
}

// MARK: small views (top-left origin, like Tk's place())

class FlippedView: NSView {
    override var isFlipped: Bool { true }
}

/// Text drawn centred vertically in its frame. Clicks fall through to the
/// window (so it drags) unless onClick is set.
final class TextView: FlippedView {
    var text = "" { didSet { if text != oldValue { needsDisplay = true } } }
    var color = NSColor.labelColor { didSet { needsDisplay = true } }
    var textFont = font(12) { didSet { needsDisplay = true } }
    var alignRight = false
    var onClick: (() -> Void)? { didSet { window?.invalidateCursorRects(for: self) } }

    override func draw(_ dirtyRect: NSRect) {
        let s = NSAttributedString(string: text, attributes: [.font: textFont, .foregroundColor: color])
        let size = s.size()
        let x = alignRight ? bounds.width - size.width : 0
        s.draw(with: NSRect(x: x, y: (bounds.height - size.height) / 2, width: min(size.width, bounds.width),
                            height: size.height),
               options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
    }

    func textWidth() -> CGFloat {
        NSAttributedString(string: text, attributes: [.font: textFont]).size().width.rounded(.up)
    }

    override func hitTest(_ point: NSPoint) -> NSView? { onClick == nil ? nil : super.hitTest(point) }
    override func mouseDown(with event: NSEvent) { onClick?() }
    override func resetCursorRects() { if onClick != nil { addCursorRect(bounds, cursor: .pointingHand) } }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// A flat button: text or an SF Symbol, filled, optional 1 px border.
final class FlatButton: FlippedView {
    var title = "" { didSet { needsDisplay = true } }
    var symbol: String? { didSet { needsDisplay = true } }
    var fill = NSColor.clear, fg = NSColor.labelColor, border: NSColor? = nil
    var bold = false
    var onClick: (() -> Void)?

    override func draw(_ dirtyRect: NSRect) {
        let r = bounds.insetBy(dx: 0.5, dy: 0.5)
        let path = NSBezierPath(roundedRect: r, xRadius: 4, yRadius: 4)
        fill.setFill()
        path.fill()
        if let b = border {
            b.setStroke()
            path.lineWidth = 1
            path.stroke()
        }
        if let name = symbol,
           let img = NSImage(systemSymbolName: name, accessibilityDescription: name)?
               .withSymbolConfiguration(NSImage.SymbolConfiguration(pointSize: 11, weight: .semibold)
                   .applying(NSImage.SymbolConfiguration(paletteColors: [fg]))) {
            let s = img.size
            img.draw(in: NSRect(x: (bounds.width - s.width) / 2, y: (bounds.height - s.height) / 2,
                                width: s.width, height: s.height),
                     from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
        } else {
            let s = NSAttributedString(string: title, attributes: [.font: font(12, bold: bold), .foregroundColor: fg])
            let size = s.size()
            s.draw(at: NSPoint(x: (bounds.width - size.width) / 2, y: (bounds.height - size.height) / 2))
        }
    }

    override func mouseDown(with event: NSEvent) { onClick?() }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .pointingHand) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// Five short segments, lit from the left: "is sound arriving", not loudness.
final class MeterView: FlippedView {
    var level = 0 { didSet { if level != oldValue { needsDisplay = true } } }
    var on = NSColor.systemBlue, off = NSColor.gray

    override func draw(_ dirtyRect: NSRect) {
        for i in 0..<5 {
            (i < level ? on : off).setFill()
            NSRect(x: CGFloat(i * 7), y: 0, width: 5, height: 10).fill()
        }
    }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

final class DotView: FlippedView {
    var color = NSColor.systemRed { didSet { needsDisplay = true } }
    override func draw(_ dirtyRect: NSRect) {
        color.setFill()
        NSBezierPath(ovalIn: bounds.insetBy(dx: 0.5, dy: 0.5)).fill()
    }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

/// The window's background: drawn here, and it drags the window (the whole
/// window drags like a title bar, except its controls).
final class RootView: FlippedView {
    var bg = NSColor.white, border = NSColor.gray
    var draggable = true
    var onDragEnd: (() -> Void)?
    private var start: (NSPoint, NSPoint)?
    private var moved = false

    override func draw(_ dirtyRect: NSRect) {
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 10, yRadius: 10)
        bg.setFill()
        path.fill()
        border.setStroke()
        path.lineWidth = 1
        path.stroke()
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        guard draggable, let w = window else { return }
        start = (w.frame.origin, NSEvent.mouseLocation)
        moved = false
    }

    override func mouseDragged(with event: NSEvent) {
        guard let w = window, let (origin, ptr) = start else { return }
        let now = NSEvent.mouseLocation
        w.setFrameOrigin(NSPoint(x: origin.x + now.x - ptr.x, y: origin.y + now.y - ptr.y))
        moved = true
    }

    override func mouseUp(with event: NSEvent) {
        if moved { onDragEnd?() }
        start = nil
        moved = false
    }
}

final class WidgetPanel: NSPanel {
    override var canBecomeKey: Bool { true }      // the name box needs typing
    override var canBecomeMain: Bool { false }
}

final class PopupPanel: NSPanel {
    override var canBecomeKey: Bool { false }     // clicking a name never takes the keyboard from the box
    override var canBecomeMain: Bool { false }
}

/// The name box's cell: text centred vertically in the 28 pt field and inset 6 pt from the left, for
/// drawing and for the editor alike (a plain NSTextFieldCell pins the text to the top-left corner).
final class PaddedCell: NSTextFieldCell {
    let inset: CGFloat = 6

    private func centred(_ rect: NSRect) -> NSRect {
        var r = rect.insetBy(dx: inset, dy: 0)
        let f = font ?? NSFont.systemFont(ofSize: 12)
        let h = ceil(f.ascender - f.descender + f.leading)
        r.origin.y = rect.minY + floor((rect.height - h) / 2)
        r.size.height = h
        return r
    }

    override func drawingRect(forBounds rect: NSRect) -> NSRect {
        centred(super.drawingRect(forBounds: rect))
    }

    override func edit(withFrame rect: NSRect, in controlView: NSView, editor textObj: NSText,
                       delegate: Any?, event: NSEvent?) {
        super.edit(withFrame: centred(rect), in: controlView, editor: textObj, delegate: delegate, event: event)
    }

    override func select(withFrame rect: NSRect, in controlView: NSView, editor textObj: NSText,
                         delegate: Any?, start selStart: Int, length selLength: Int) {
        super.select(withFrame: centred(rect), in: controlView, editor: textObj, delegate: delegate,
                     start: selStart, length: selLength)
    }
}

/// The name box: tells the widget when it gets focus, so the list opens on click.
final class NameField: NSTextField {
    var onFocus: (() -> Void)?
    override func becomeFirstResponder() -> Bool {
        let ok = super.becomeFirstResponder()
        if ok { onFocus?() }
        return ok
    }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        guard event.type == .keyDown, currentEditor() != nil,
              event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command,
              let k = event.charactersIgnoringModifiers else { return super.performKeyEquivalent(with: event) }
        let actions: [String: Selector] = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)),
                                           "v": #selector(NSText.paste(_:)), "a": #selector(NSText.selectAll(_:))]
        if let a = actions[k], NSApp.sendAction(a, to: nil, from: self) { return true }
        return super.performKeyEquivalent(with: event)
    }
}

// MARK: the widget

final class Widget: NSObject, NSTextFieldDelegate {
    var send: (([String: Any]) -> Void)?
    private var panel: WidgetPanel?
    private var pal = LIGHT
    private let root = RootView(frame: NSRect(x: 0, y: 0, width: BASE_W, height: BASE_H))
    private let dot = DotView(frame: NSRect(x: 10, y: 14, width: 8, height: 8))
    private let status = TextView(frame: NSRect(x: 24, y: 9, width: 150, height: 18))
    private let timer = TextView(frame: NSRect(x: BASE_W - 30 - 60, y: 9, width: 60, height: 18))
    private let close = FlatButton(frame: NSRect(x: BASE_W - 26, y: 9, width: 16, height: 18))
    private var devLabel: [String: TextView] = [:]
    private var meter: [String: MeterView] = [:]
    private let chips = TextView(frame: NSRect(x: 10, y: 59, width: 0, height: 32))
    private let entry = NameField(frame: NSRect(x: 10, y: 61, width: 132, height: 28))
    private let pauseBtn = FlatButton(frame: NSRect(x: BASE_W - 92, y: 59, width: 36, height: 32))
    private let stopBtn = FlatButton(frame: NSRect(x: BASE_W - 60, y: 59, width: 50, height: 32))
    private let line = TextView(frame: NSRect(x: 10, y: 97, width: 220, height: 14))
    private let discard = FlatButton(frame: NSRect(x: 8, y: 95, width: 18, height: 18))
    private var idle: Bool?
    private var lineKind = ""
    private var hasPeople = false

    // name box suggestions (Python sends them; Up/Down/Return/Escape are handled here)
    private var querySeq = 0
    private var shownSeq = -1
    private var items: [[String: Any]] = []
    private var head = ""
    private var sel = 0
    private var pop: PopupPanel?

    override init() {
        super.init()
        for (track, label, x0) in [("mic", "You", CGFloat(10)), ("call", "Call", CGFloat(122))] {
            let b = TextView(frame: NSRect(x: x0, y: 33, width: 48, height: 20))
            b.text = "\(label) ▾"
            b.onClick = { [weak self] in self?.send?(["t": "device_menu_open", "track": track]) }
            devLabel[track] = b
            meter[track] = MeterView(frame: NSRect(x: x0 + 50, y: 38, width: 33, height: 10))
        }
        timer.alignRight = true
        timer.textFont = NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        close.symbol = "minus"                  // hides the window; it never discards (the trash icon does)
        close.toolTip = "Hide window"
        discard.symbol = "trash"
        discard.toolTip = "Discard recording"
        discard.isHidden = true
        discard.onClick = { [weak self] in self?.send?(["t": "click", "what": "discard"]) }
        close.onClick = { [weak self] in
            self?.hide()
            self?.send?(["t": "click", "what": "close"])
        }
        pauseBtn.onClick = { [weak self] in self?.send?(["t": "click", "what": "pause"]) }
        stopBtn.onClick = { [weak self] in self?.send?(["t": "click", "what": "primary"]) }
        line.onClick = nil
        status.textFont = font(12, bold: true)
        let cell = PaddedCell(textCell: "")
        cell.isEditable = true
        cell.isSelectable = true
        entry.cell = cell
        entry.isBordered = false
        entry.focusRingType = .none
        entry.drawsBackground = true
        entry.font = font(12)
        entry.delegate = self
        entry.wantsLayer = true
        entry.layer?.borderWidth = 1
        entry.layer?.cornerRadius = 4
        entry.cell?.usesSingleLineMode = true
        entry.cell?.wraps = false
        entry.cell?.isScrollable = true
        entry.onFocus = { [weak self] in self?.query() }
        root.onDragEnd = { [weak self] in self?.dragEnded() }
        let views: [NSView] = [dot, status, timer, close, devLabel["mic"]!, meter["mic"]!, devLabel["call"]!,
                               meter["call"]!, chips, entry, pauseBtn, stopBtn, line, discard]
        for v in views {
            root.addSubview(v)
        }
    }

    private func build() -> WidgetPanel {
        let p = WidgetPanel(contentRect: NSRect(x: 0, y: 0, width: BASE_W, height: BASE_H),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.level = .floating
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        p.isFloatingPanel = true
        p.becomesKeyOnlyIfNeeded = true        // only the name box takes the keyboard
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        p.contentView = root
        panel = p
        applyPalette()
        moveHome()
        return p
    }

    private func applyPalette() {
        pal = currentPalette()
        root.bg = pal.bg
        root.border = pal.border
        root.needsDisplay = true
        status.color = pal.fg
        timer.color = pal.fg
        close.fg = pal.muted
        chips.color = pal.fg
        for t in ["mic", "call"] {
            devLabel[t]?.color = pal.fg
            meter[t]?.on = pal.meter
            meter[t]?.off = pal.track
            meter[t]?.needsDisplay = true
        }
        entry.backgroundColor = pal.btn
        entry.textColor = pal.fg
        entry.layer?.borderColor = pal.border.cgColor
        pauseBtn.fill = pal.btn
        pauseBtn.fg = pal.fg
        pauseBtn.border = pal.border
        stopBtn.fill = pal.stop
        stopBtn.fg = pal.stopfg
        for v in [pauseBtn, stopBtn, close] { v.needsDisplay = true }
    }

    // MARK: placement (frame origin = bottom-left, in screen points)

    private func screen(for point: NSPoint?) -> NSScreen {
        if let p = point, let s = NSScreen.screens.first(where: { NSMouseInRect(p, $0.frame, false) }) { return s }
        return NSScreen.main ?? NSScreen.screens[0]
    }

    private func clamped(_ o: NSPoint) -> NSPoint {
        let vis = screen(for: NSPoint(x: o.x + BASE_W / 2, y: o.y + BASE_H / 2)).visibleFrame
        return NSPoint(x: min(max(o.x, vis.minX), vis.maxX - BASE_W), y: min(max(o.y, vis.minY), vis.maxY - BASE_H))
    }

    func moveHome() {
        let vis = (NSScreen.main ?? NSScreen.screens[0]).visibleFrame
        panel?.setFrameOrigin(NSPoint(x: vis.maxX - BASE_W - 12, y: vis.minY + 12))
    }

    func show(pos: [NSNumber]?) {
        let p = panel ?? build()
        applyPalette()
        if let pos = pos, pos.count == 2 {
            p.setFrameOrigin(clamped(NSPoint(x: pos[0].doubleValue, y: pos[1].doubleValue)))
        }
        p.orderFrontRegardless()
    }

    func hide() {
        closePop()
        if let p = panel, p.isKeyWindow { p.makeFirstResponder(nil) }
        panel?.orderOut(nil)
    }

    private func dragEnded() {
        guard let p = panel else { return }
        let o = clamped(p.frame.origin)
        p.setFrameOrigin(o)
        send?(["t": "moved", "x": Int(o.x.rounded()), "y": Int(o.y.rounded())])
    }

    // MARK: drawing the model

    private func placeControls(idle: Bool) {
        pauseBtn.isHidden = idle
        entry.isHidden = idle
        chips.isHidden = idle
        if idle {
            stopBtn.frame = NSRect(x: BASE_W - 92, y: 59, width: 82, height: 32)
            stopBtn.symbol = nil
            stopBtn.title = "Record"
            stopBtn.bold = true
        } else {
            stopBtn.frame = NSRect(x: BASE_W - 60, y: 59, width: 50, height: 32)
            placeEntry()
        }
    }

    private func placeEntry() {
        let chipW = chips.text.isEmpty ? 0 : chips.textWidth()
        chips.frame = NSRect(x: 10, y: 59, width: chipW, height: 32)
        let x = 10 + chipW + (chipW > 0 ? 4 : 0)
        entry.frame = NSRect(x: x, y: 61, width: 142 - x, height: 28)
    }

    func render(_ m: [String: Any], hasPeople: Bool) {
        guard panel != nil else { return }
        let isIdle = m["idle"] as? Bool ?? false
        if isIdle != idle {
            idle = isIdle
            placeControls(idle: isIdle)
        }
        let paused = m["paused"] as? Bool ?? false
        let priv = m["private"] as? Bool ?? false
        let tint = isDark() ? PRIVATE_DARK : PRIVATE_LIGHT
        let bg = priv ? tint.bg : pal.bg, border = priv ? tint.border : pal.border
        if root.bg != bg || root.border != border {
            root.bg = bg
            root.border = border
            root.needsDisplay = true
        }
        status.text = m["status"] as? String ?? ""
        dot.color = paused ? pal.paus : pal.stop
        timer.text = m["elapsed"] as? String ?? ""
        let meters = m["meters"] as? [String: NSNumber] ?? [:]
        let warnSide = m["warn_side"] as? String
        for t in ["mic", "call"] {
            meter[t]?.level = meters[t]?.intValue ?? 0
            let warn = warnSide == t
            devLabel[t]?.color = warn ? pal.amb : pal.fg
            devLabel[t]?.textFont = font(12, bold: warn)
        }
        pauseBtn.symbol = paused ? "play.fill" : "pause.fill"
        if !isIdle {
            if let label = m["stop_label"] as? String, !label.isEmpty {
                stopBtn.symbol = nil
                stopBtn.title = label
                stopBtn.bold = true
            } else {
                stopBtn.symbol = "stop.fill"
            }
            let c = m["chips"] as? String ?? ""
            if c != chips.text {
                chips.text = c
                placeEntry()
            }
        }
        stopBtn.needsDisplay = true
        if hasPeople != self.hasPeople || entry.placeholderAttributedString == nil {
            self.hasPeople = hasPeople
            entry.placeholderAttributedString = NSAttributedString(
                string: hasPeople ? "" : "Add person", attributes: [.font: font(12), .foregroundColor: pal.muted])
        }
        let l = m["line"] as? [Any] ?? []
        let text = l.first as? String ?? ""
        lineKind = l.count > 1 ? (l[1] as? String ?? "") : ""
        let link = lineKind.hasPrefix("discard")
        // Discard is a trash icon (his feedback, 4 Dec): first click arms it ("Click again to discard"
        // beside it, in the stop colour), the second discards. Other lines are text, as before.
        discard.isHidden = !link
        discard.fg = lineKind == "discard_armed" ? pal.stop : pal.muted
        discard.needsDisplay = true
        line.frame = link ? NSRect(x: 30, y: 97, width: 200, height: 14) : NSRect(x: 10, y: 97, width: 220, height: 14)
        line.text = link ? (lineKind == "discard_armed" ? text : "") : text
        line.color = lineKind == "warn" ? pal.amb : lineKind == "discard_armed" ? pal.stop : pal.muted
        line.textFont = font(11, bold: lineKind == "warn" || lineKind == "discard_armed")
        line.onClick = link ? { [weak self] in self?.send?(["t": "click", "what": "discard"]) } : nil
    }

    // MARK: device menu

    private var menuTarget = MenuTarget()

    func showDeviceMenu(_ m: [String: Any]) {
        guard let track = m["track"] as? String, let anchor = devLabel[track] else { return }
        let menu = NSMenu()
        menu.autoenablesItems = false
        let header = NSMenuItem(title: m["header"] as? String ?? "", action: nil, keyEquivalent: "")
        header.isEnabled = false
        menu.addItem(header)
        let current = m["current"] as? String
        var choices: [(String, String?)] = [(m["default_label"] as? String ?? "System default", nil)]
        for n in m["names"] as? [String] ?? [] { choices.append((n, n)) }
        for (label, value) in choices {
            let item = NSMenuItem(title: label, action: #selector(MenuTarget.picked(_:)), keyEquivalent: "")
            item.target = menuTarget
            item.state = value == current ? .on : .off
            item.representedObject = value
            menu.addItem(item)
        }
        menuTarget.onPick = { [weak self] value in
            self?.send?(["t": "device_pick", "track": track, "name": value ?? NSNull()])
        }
        _ = menu.popUp(positioning: nil, at: NSPoint(x: 0, y: anchor.bounds.height + 2), in: anchor)
    }

    // MARK: name box

    private func query() {
        querySeq += 1
        send?(["t": "name_query", "seq": querySeq, "text": entry.stringValue])
    }

    func controlTextDidChange(_ obj: Notification) {
        sel = 0
        query()
    }

    func controlTextDidEndEditing(_ obj: Notification) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { [weak self] in self?.closePop() }
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy sel: Selector) -> Bool {
        switch sel {
        case #selector(NSResponder.moveDown(_:)):
            move(1)
        case #selector(NSResponder.moveUp(_:)):
            move(-1)
        case #selector(NSResponder.insertNewline(_:)):
            pick(self.sel)
        case #selector(NSResponder.cancelOperation(_:)):
            closePop()
            endEditing()
        default:
            return false
        }
        return true
    }

    private func move(_ d: Int) {
        guard !items.isEmpty else { return }
        sel = ((sel + d) % items.count + items.count) % items.count
        drawPop()
    }

    private func pick(_ i: Int) {
        if i >= 0 && i < items.count {
            send?(["t": "name_pick", "seq": shownSeq, "index": i])
        }
        items = []
        sel = 0
        closePop()
        entry.stringValue = ""
        endEditing()
    }

    private func endEditing() {
        panel?.makeFirstResponder(nil)
        // the panel stays key after editing; hand the keyboard back to the app in front (the call)
        if let front = NSWorkspace.shared.frontmostApplication, front != NSRunningApplication.current {
            front.activate()
        }
    }

    func showSuggestions(_ m: [String: Any]) {
        guard let seq = m["seq"] as? Int, seq == querySeq, let p = panel, p.isVisible,
              p.firstResponder === entry.currentEditor() || p.firstResponder === entry else { return }
        shownSeq = seq
        head = m["head"] as? String ?? ""
        items = m["items"] as? [[String: Any]] ?? []
        if items.isEmpty {
            closePop()
            return
        }
        sel = min(sel, items.count - 1)
        drawPop()
    }

    private func drawPop() {
        guard let w = panel else { return }
        let rows = CGFloat(items.count + (head.isEmpty ? 0 : 1))
        let ph = ROW_H * rows + 8
        let pp: PopupPanel
        if let existing = pop {
            pp = existing
        } else {
            pp = PopupPanel(contentRect: NSRect(x: 0, y: 0, width: POP_W, height: ph),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            pp.level = .floating
            pp.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
            pp.isOpaque = false
            pp.backgroundColor = .clear
            pp.hasShadow = true
            pp.hidesOnDeactivate = false
            pop = pp
        }
        let content = RootView(frame: NSRect(x: 0, y: 0, width: POP_W, height: ph))
        content.bg = pal.bg
        content.border = pal.border
        content.draggable = false
        var y: CGFloat = 4
        if !head.isEmpty {
            let h = TextView(frame: NSRect(x: 10, y: y, width: POP_W - 20, height: ROW_H))
            h.text = head
            h.color = pal.muted
            h.textFont = font(11)
            content.addSubview(h)
            y += ROW_H
        }
        for (i, s) in items.enumerated() {
            let row = RowView(frame: NSRect(x: 4, y: y, width: POP_W - 8, height: ROW_H))
            row.fill = i == sel ? pal.sel : pal.bg
            let name = s["name"] as? String ?? ""
            row.title = (s["new"] as? Bool ?? false) ? "New: \"\(name)\"" : name
            row.hint = s["hint"] as? String ?? ""
            row.fg = pal.fg
            row.muted = pal.muted
            row.onClick = { [weak self] in self?.pick(i) }
            content.addSubview(row)
            y += ROW_H
        }
        pp.contentView = content
        // left of the window, bottom edges level; above it if there's no room on the left
        let wf = w.frame
        var x = wf.minX - POP_W - 8
        var oy = wf.minY
        let vis = screen(for: NSPoint(x: wf.midX, y: wf.midY)).visibleFrame
        if x < vis.minX {
            x = wf.maxX - POP_W
            oy = wf.maxY + 8
        }
        x = min(max(x, vis.minX), vis.maxX - POP_W)
        oy = min(max(oy, vis.minY), vis.maxY - ph)
        pp.setFrame(NSRect(x: x, y: oy, width: POP_W, height: ph), display: true)
        pp.orderFrontRegardless()
    }

    private func closePop() {
        pop?.orderOut(nil)
    }
}

/// One name in the suggestion list.
final class RowView: FlippedView {
    var title = "", hint = ""
    var fill = NSColor.clear, fg = NSColor.labelColor, muted = NSColor.secondaryLabelColor
    var onClick: (() -> Void)?

    override func draw(_ dirtyRect: NSRect) {
        fill.setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 4, yRadius: 4).fill()
        let t = NSAttributedString(string: title, attributes: [.font: font(12), .foregroundColor: fg])
        let ts = t.size()
        t.draw(with: NSRect(x: 6, y: (bounds.height - ts.height) / 2, width: bounds.width - 120, height: ts.height),
               options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
        if !hint.isEmpty {
            let h = NSAttributedString(string: hint, attributes: [.font: font(11), .foregroundColor: muted])
            let hs = h.size()
            h.draw(at: NSPoint(x: bounds.width - 6 - min(hs.width, 100), y: (bounds.height - hs.height) / 2))
        }
    }

    override func mouseDown(with event: NSEvent) { onClick?() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class MenuTarget: NSObject {
    var onPick: ((String?) -> Void)?
    @objc func picked(_ sender: NSMenuItem) {
        onPick?(sender.representedObject as? String)
    }
}
