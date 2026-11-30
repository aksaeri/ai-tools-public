import Carbon
import Foundation

/// Global shortcuts through Carbon's RegisterEventHotKey, which needs no
/// Accessibility permission. Specs are muesli's strings ("ctrl+alt+r"):
/// ctrl = ⌃, alt = ⌥, shift = ⇧, win = ⌘. Keys are by position (ANSI layout).
final class Hotkeys {
    static weak var shared: Hotkeys?
    var send: (([String: Any]) -> Void)?
    private var refs: [EventHotKeyRef] = []
    private var names: [UInt32: String] = [:]

    func installHandler() {
        Hotkeys.shared = self
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, event, _ -> OSStatus in
            var hk = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil,
                              MemoryLayout<EventHotKeyID>.size, nil, &hk)
            let id = hk.id
            DispatchQueue.main.async { Hotkeys.shared?.fired(id) }
            return noErr
        }, 1, &spec, nil, nil)
    }

    func unbindAll() {
        for r in refs { UnregisterEventHotKey(r) }
        refs = []
        names = [:]
    }

    /// Registers record and pause (replacing what was registered). Returns the names that failed.
    func bind(_ specs: [String: String]) -> [String] {
        unbindAll()
        var failed: [String] = []
        var next: UInt32 = 1
        for name in ["record", "pause"] {
            guard let spec = specs[name] else { continue }
            defer { next += 1 }
            guard let (code, mods) = Hotkeys.parse(spec) else {
                failed.append(name)
                continue
            }
            var ref: EventHotKeyRef?
            let id = EventHotKeyID(signature: OSType(0x6D75_736C), id: next)       // 'musl'
            let st = RegisterEventHotKey(code, mods, id, GetApplicationEventTarget(), 0, &ref)
            if st == noErr, let r = ref {
                refs.append(r)
                names[next] = name
            } else {
                Log.write("shortcut \(spec) not registered (\(st))")
                failed.append(name)
            }
        }
        return failed
    }

    private func fired(_ id: UInt32) {
        if let n = names[id] { send?(["t": "hotkey", "name": n]) }
    }

    static func parse(_ spec: String) -> (UInt32, UInt32)? {
        let parts = spec.lowercased().split(separator: "+").map { $0.trimmingCharacters(in: .whitespaces) }
        guard let key = parts.last, let code = keyCodes[key] else { return nil }
        var mods: UInt32 = 0
        for m in parts.dropLast() {
            switch m {
            case "ctrl", "control": mods |= UInt32(controlKey)
            case "alt", "option": mods |= UInt32(optionKey)
            case "shift": mods |= UInt32(shiftKey)
            case "win", "cmd", "command": mods |= UInt32(cmdKey)
            default: return nil
            }
        }
        return (UInt32(code), mods)
    }

    /// The spec for a key press (Settings): nil for a bare key or a key muesli can't name.
    static func spec(keyCode: UInt16, flags: NSEventModifierFlagsBits) -> String? {
        guard let key = keyNames[Int(keyCode)] else { return nil }
        var mods: [String] = []
        if flags.control { mods.append("ctrl") }
        if flags.option { mods.append("alt") }
        if flags.shift { mods.append("shift") }
        if flags.command { mods.append("win") }
        guard flags.control || flags.option || flags.command else { return nil }   // as on Windows
        return (mods + [key]).joined(separator: "+")
    }

    static func display(_ spec: String) -> String {
        let parts = spec.lowercased().split(separator: "+").map(String.init)
        guard let key = parts.last else { return "" }
        let mods = Set(parts.dropLast())
        var s = ""
        if mods.contains("ctrl") || mods.contains("control") { s += "⌃" }
        if mods.contains("alt") || mods.contains("option") { s += "⌥" }
        if mods.contains("shift") { s += "⇧" }
        if mods.contains("win") || mods.contains("cmd") || mods.contains("command") { s += "⌘" }
        return s + (key.count == 1 ? key.uppercased() : key.capitalized)
    }

    static let keyCodes: [String: Int] = [
        "a": kVK_ANSI_A, "b": kVK_ANSI_B, "c": kVK_ANSI_C, "d": kVK_ANSI_D, "e": kVK_ANSI_E, "f": kVK_ANSI_F,
        "g": kVK_ANSI_G, "h": kVK_ANSI_H, "i": kVK_ANSI_I, "j": kVK_ANSI_J, "k": kVK_ANSI_K, "l": kVK_ANSI_L,
        "m": kVK_ANSI_M, "n": kVK_ANSI_N, "o": kVK_ANSI_O, "p": kVK_ANSI_P, "q": kVK_ANSI_Q, "r": kVK_ANSI_R,
        "s": kVK_ANSI_S, "t": kVK_ANSI_T, "u": kVK_ANSI_U, "v": kVK_ANSI_V, "w": kVK_ANSI_W, "x": kVK_ANSI_X,
        "y": kVK_ANSI_Y, "z": kVK_ANSI_Z,
        "0": kVK_ANSI_0, "1": kVK_ANSI_1, "2": kVK_ANSI_2, "3": kVK_ANSI_3, "4": kVK_ANSI_4, "5": kVK_ANSI_5,
        "6": kVK_ANSI_6, "7": kVK_ANSI_7, "8": kVK_ANSI_8, "9": kVK_ANSI_9,
        ";": kVK_ANSI_Semicolon, "=": kVK_ANSI_Equal, ",": kVK_ANSI_Comma, "-": kVK_ANSI_Minus,
        ".": kVK_ANSI_Period, "/": kVK_ANSI_Slash, "`": kVK_ANSI_Grave, "[": kVK_ANSI_LeftBracket,
        "\\": kVK_ANSI_Backslash, "]": kVK_ANSI_RightBracket, "'": kVK_ANSI_Quote,
        "f1": kVK_F1, "f2": kVK_F2, "f3": kVK_F3, "f4": kVK_F4, "f5": kVK_F5, "f6": kVK_F6, "f7": kVK_F7,
        "f8": kVK_F8, "f9": kVK_F9, "f10": kVK_F10, "f11": kVK_F11, "f12": kVK_F12, "f13": kVK_F13,
        "f14": kVK_F14, "f15": kVK_F15, "f16": kVK_F16, "f17": kVK_F17, "f18": kVK_F18, "f19": kVK_F19,
        "f20": kVK_F20,
    ]
    static let keyNames: [Int: String] = Dictionary(uniqueKeysWithValues: keyCodes.map { ($0.value, $0.key) })
}

/// The modifier keys of a press, without importing AppKit here.
struct NSEventModifierFlagsBits {
    var control = false, option = false, shift = false, command = false
}
