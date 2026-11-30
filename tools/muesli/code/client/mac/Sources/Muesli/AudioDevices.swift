import CoreAudio
import Foundation

/// The Mac's audio devices and defaults, for Python: which mic and output are
/// the defaults (it reopens the recording when they change) and which devices
/// are Bluetooth (names don't say so on a Mac).
final class AudioDevices {
    var onChange: (() -> Void)?
    private var pending = false

    func start() {
        for sel in [kAudioHardwarePropertyDevices, kAudioHardwarePropertyDefaultInputDevice,
                    kAudioHardwarePropertyDefaultOutputDevice] {
            var addr = AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal,
                                                  mElement: kAudioObjectPropertyElementMain)
            AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, DispatchQueue.main) {
                [weak self] _, _ in self?.changed()
            }
        }
    }

    private func changed() {
        if pending { return }                 // a plug-in fires several of these at once
        pending = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            self?.pending = false
            self?.onChange?()
        }
    }

    func message() -> [String: Any] {
        let devices = AudioDevices.all().map { id -> [String: Any] in
            ["name": AudioDevices.string(id, kAudioObjectPropertyName) ?? "",
             "uid": AudioDevices.string(id, kAudioDevicePropertyDeviceUID) ?? "",
             "input": AudioDevices.hasStreams(id, input: true),
             "output": AudioDevices.hasStreams(id, input: false),
             "bluetooth": AudioDevices.isBluetooth(id)]
        }
        return ["t": "audio",
                "default_input": AudioDevices.describe(AudioDevices.defaultDevice(input: true)),
                "default_output": AudioDevices.describe(AudioDevices.defaultDevice(input: false)),
                "devices": devices]
    }

    // MARK: Core Audio helpers (also used by the tap)

    static func address(_ sel: AudioObjectPropertySelector,
                        _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    static func all() -> [AudioObjectID] {
        var addr = address(kAudioHardwarePropertyDevices)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr
        else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr
        else { return [] }
        return ids
    }

    static func defaultDevice(input: Bool) -> AudioObjectID {
        var addr = address(input ? kAudioHardwarePropertyDefaultInputDevice : kAudioHardwarePropertyDefaultOutputDevice)
        var id = AudioObjectID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioObjectID>.size)
        AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &id)
        return id
    }

    static func describe(_ id: AudioObjectID) -> Any {
        guard id != kAudioObjectUnknown else { return NSNull() }
        return ["uid": string(id, kAudioDevicePropertyDeviceUID) ?? "", "name": string(id, kAudioObjectPropertyName) ?? ""]
    }

    static func string(_ id: AudioObjectID, _ sel: AudioObjectPropertySelector) -> String? {
        var addr = address(sel)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        let st = AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value)
        guard st == noErr, let v = value else { return nil }
        return v.takeRetainedValue() as String
    }

    static func hasStreams(_ id: AudioObjectID, input: Bool) -> Bool {
        var addr = address(kAudioDevicePropertyStreams, input ? kAudioObjectPropertyScopeInput : kAudioObjectPropertyScopeOutput)
        var size: UInt32 = 0
        return AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr && size > 0
    }

    static func isBluetooth(_ id: AudioObjectID) -> Bool {
        var addr = address(kAudioDevicePropertyTransportType)
        var t: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &t) == noErr else { return false }
        return t == kAudioDeviceTransportTypeBluetooth || t == kAudioDeviceTransportTypeBluetoothLE
    }
}
