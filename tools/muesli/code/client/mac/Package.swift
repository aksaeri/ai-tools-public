// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "Muesli",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(
            name: "Muesli",
            path: "Sources/Muesli",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("AVFoundation"),
                .linkedFramework("Carbon"),
                .linkedFramework("CoreAudio"),
                .linkedFramework("AudioToolbox"),
                .linkedFramework("UserNotifications"),
            ]
        )
    ]
)
