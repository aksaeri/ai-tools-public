// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "Muesli",
    platforms: [.macOS(.v14)],
    dependencies: [
        // On-device transcription and diarization for recordings kept on the Mac (local mode).
        // Pinned: the revision read when Transcribe.swift was written (1 Dec 2026).
        .package(url: "https://github.com/FluidInference/FluidAudio", revision: "5be40c5efd544dfa8dcc6feea22c8068e5a10763"),
    ],
    targets: [
        .executableTarget(
            name: "Muesli",
            dependencies: [.product(name: "FluidAudio", package: "FluidAudio")],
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
