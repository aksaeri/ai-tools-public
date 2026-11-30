import Foundation
import UserNotifications

/// "Saved" and "Ready to check" (Review / File as is), silent, like the Windows toasts.
/// A notification with the same id replaces the earlier one; "Saved" leaves after
/// expire_s unless something newer took its id.
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    var send: (([String: Any]) -> Void)?
    private let center = UNUserNotificationCenter.current()
    private var tokens: [String: Int] = [:]
    private var counter = 0
    private var categories: [String: UNNotificationCategory] = [:]

    func setUp() {
        center.delegate = self
        _ = category(for: ["Review", "File as is"])          // registered before the first one is needed
        center.requestAuthorization(options: [.alert]) { granted, err in
            Log.write("notifications: \(granted ? "allowed" : "not allowed")\(err.map { " (\($0.localizedDescription))" } ?? "")")
        }
    }

    private func category(for labels: [String]) -> String {
        let id = "buttons:" + labels.joined(separator: "|")
        if categories[id] == nil {
            let actions = labels.enumerated().map { i, label in
                UNNotificationAction(identifier: "b\(i)", title: label, options: [])
            }
            categories[id] = UNNotificationCategory(identifier: id, actions: actions, intentIdentifiers: [], options: [])
            center.setNotificationCategories(Set(categories.values))
        }
        return id
    }

    func post(_ m: [String: Any]) {
        let ident = (m["id"] as? String) ?? UUID().uuidString
        let buttons = (m["buttons"] as? [[String]]) ?? []
        let content = UNMutableNotificationContent()
        content.title = m["title"] as? String ?? ""
        content.body = m["body"] as? String ?? ""
        content.userInfo = ["default": m["default"] as? String ?? "", "args": buttons.map { $0.count > 1 ? $0[1] : "" }]
        if !buttons.isEmpty {
            content.categoryIdentifier = category(for: buttons.map { $0.first ?? "" })
        }
        counter += 1
        let token = counter
        tokens[ident] = token
        center.removeDeliveredNotifications(withIdentifiers: [ident])
        center.add(UNNotificationRequest(identifier: ident, content: content, trigger: nil)) { err in
            if let err = err { Log.write("notification failed: \(err.localizedDescription)") }
        }
        if let expire = (m["expire_s"] as? NSNumber)?.doubleValue {
            DispatchQueue.main.asyncAfter(deadline: .now() + expire) { [weak self] in
                guard let self = self, self.tokens[ident] == token else { return }
                self.center.removeDeliveredNotifications(withIdentifiers: [ident])
            }
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        var arg = ""
        let action = response.actionIdentifier
        if action == UNNotificationDefaultActionIdentifier {
            arg = info["default"] as? String ?? ""
        } else if action.hasPrefix("b"), let i = Int(action.dropFirst()), let args = info["args"] as? [String], i < args.count {
            arg = args[i]
        }
        if !arg.isEmpty {
            DispatchQueue.main.async { [weak self] in self?.send?(["t": "notification", "arg": arg]) }
        }
        completionHandler()
    }
}
