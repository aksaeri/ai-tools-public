import AppKit

/// The menu bar item: the Windows tray menu, rebuilt from the list Python sends.
final class StatusMenu: NSObject {
    var send: (([String: Any]) -> Void)?
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let menu = NSMenu()

    override init() {
        super.init()
        menu.autoenablesItems = false
        item.menu = menu
        item.button?.image = NSImage(systemSymbolName: "bubble.left.and.bubble.right", accessibilityDescription: "muesli")
        item.button?.toolTip = "muesli"
    }

    func update(_ m: [String: Any]) {
        if let tip = m["tooltip"] as? String { item.button?.toolTip = tip }
        if let b64 = m["icon"] as? String, let data = Data(base64Encoded: b64), let img = NSImage(data: data) {
            img.size = NSSize(width: 18, height: 18)
            img.isTemplate = m["template"] as? Bool ?? false
            item.button?.image = img
        }
        guard let items = m["menu"] as? [[String: Any]] else { return }
        fill(menu, items)
    }

    private func fill(_ menu: NSMenu, _ items: [[String: Any]]) {
        menu.removeAllItems()
        for i in items {
            if i["sep"] as? Bool == true {
                menu.addItem(.separator())
                continue
            }
            let id = i["id"] as? String
            // ⌘, and ⌘Q as Mac apps show them (shared Mac design with Voice Key)
            let key = id == "settings" ? "," : id == "quit" ? "q" : ""
            let mi = NSMenuItem(title: i["label"] as? String ?? "", action: #selector(clicked(_:)), keyEquivalent: key)
            mi.target = self
            mi.representedObject = id
            mi.isEnabled = i["enabled"] as? Bool ?? true
            mi.state = (i["checked"] as? Bool ?? false) ? .on : .off
            if let sub = i["submenu"] as? [[String: Any]] {
                let sm = NSMenu()
                sm.autoenablesItems = false
                fill(sm, sub)
                mi.submenu = sm
                mi.action = nil
            }
            menu.addItem(mi)
        }
    }

    @objc private func clicked(_ sender: NSMenuItem) {
        if let id = sender.representedObject as? String { send?(["t": "menu", "id": id]) }
    }
}
