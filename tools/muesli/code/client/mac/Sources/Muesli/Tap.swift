import AudioToolbox
import CoreAudio
import Foundation

/// `muesli tap`: all of the Mac's sound output, as Python's "call" track.
///
/// A Core Audio process tap of every process (stereo, unmuted, so you still
/// hear the call) inside a private aggregate device clocked by the default
/// output. stdout gets one JSON header line ({"rate", "channels": 1, "output"})
/// and then mono int16 little-endian PCM. It stops when stdin closes (Python
/// stopped or died), on SIGTERM, or with code 3 when the default output
/// changes (Python then reopens it on the new one). On failure the header is
/// {"error": "..."}. Without the System Audio Recording permission macOS
/// delivers silence, which the window's "No sound from the call" line shows.
enum TapMain {
    static var termSource: DispatchSourceSignal?       // kept alive for the life of the process

    static func writeHeader(_ obj: [String: Any]) {
        guard var d = try? JSONSerialization.data(withJSONObject: obj) else { return }
        d.append(0x0A)
        try? FileHandle.standardOutput.write(contentsOf: d)
    }

    static func note(_ s: String) {
        if let d = "muesli tap: \(s)\n".data(using: .utf8) { try? FileHandle.standardError.write(contentsOf: d) }
    }

    @available(macOS 14.2, *)
    static func run() -> Never {
        let s = TapSession()
        if let err = s.open() {
            s.close()
            writeHeader(["error": err])
            exit(2)
        }
        writeHeader(["rate": s.rate, "channels": 1, "output": s.outputName])
        if let err = s.start() {
            note(err)
            s.close()
            exit(2)
        }
        // stdin closes when Python stops the recording or goes away
        Thread.detachNewThread {
            while !FileHandle.standardInput.availableData.isEmpty {}
            s.close()
            exit(0)
        }
        signal(SIGTERM, SIG_IGN)
        let term = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        term.setEventHandler { s.close(); exit(0) }
        term.resume()
        termSource = term
        var addr = AudioDevices.address(kAudioHardwarePropertyDefaultOutputDevice)
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, DispatchQueue.main) { _, _ in
            note("default output changed; stopping so muesli reopens on the new one")
            s.close()
            exit(3)
        }
        dispatchMain()
    }
}

@available(macOS 14.2, *)
final class TapSession {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var aggID = AudioObjectID(kAudioObjectUnknown)
    private var procID: AudioDeviceIOProcID?
    private let writer = DispatchQueue(label: "muesli.tap.writer")
    private var closed = false
    private let lock = NSLock()
    var rate = 48000
    var outputName = "default output"
    private var channels = 2
    private var interleaved = true
    private var logged = false

    func open() -> String? {
        let desc = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        desc.uuid = UUID()
        desc.muteBehavior = .unmuted
        desc.isPrivate = true
        desc.name = "muesli call sound"
        var st = AudioHardwareCreateProcessTap(desc, &tapID)
        guard st == noErr else { return "couldn't create the system-audio tap (Core Audio error \(st))" }

        let out = AudioDevices.defaultDevice(input: false)
        guard out != kAudioObjectUnknown, let outUID = AudioDevices.string(out, kAudioDevicePropertyDeviceUID) else {
            return "there's no default output device"
        }
        outputName = AudioDevices.string(out, kAudioObjectPropertyName) ?? outputName
        let agg: [String: Any] = [
            kAudioAggregateDeviceNameKey: "muesli call sound",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: outUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outUID]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapDriftCompensationKey: true,
                                               kAudioSubTapUIDKey: desc.uuid.uuidString]],
        ]
        st = AudioHardwareCreateAggregateDevice(agg as CFDictionary, &aggID)
        guard st == noErr else { return "couldn't create the tap's audio device (Core Audio error \(st))" }

        var addr = AudioDevices.address(kAudioTapPropertyFormat)
        var fmt = AudioStreamBasicDescription()
        var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        st = AudioObjectGetPropertyData(tapID, &addr, 0, nil, &size, &fmt)
        guard st == noErr else { return "couldn't read the tap's format (Core Audio error \(st))" }
        guard fmt.mFormatID == kAudioFormatLinearPCM, fmt.mFormatFlags & kAudioFormatFlagIsFloat != 0,
              fmt.mBitsPerChannel == 32 else {
            return "the tap's format isn't 32-bit float (flags \(fmt.mFormatFlags), \(fmt.mBitsPerChannel) bits)"
        }
        rate = Int(fmt.mSampleRate.rounded())
        channels = max(1, Int(fmt.mChannelsPerFrame))
        interleaved = fmt.mFormatFlags & kAudioFormatFlagIsNonInterleaved == 0
        return nil
    }

    func start() -> String? {
        let chans = channels, inter = interleaved
        let st = AudioDeviceCreateIOProcIDWithBlock(&procID, aggID, nil) { [weak self] _, input, _, _, _ in
            guard let self = self else { return }
            let abl = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
            // The aggregate's inputs are the output device's own inputs (AirPods, a USB headset: your
            // mic) followed by the tap's. The call is the last buffer(s), never the first.
            let tapBufs = inter ? 1 : chans
            guard abl.count >= tapBufs, tapBufs > 0 else { return }
            let first = abl.count - tapBufs
            if !self.logged {
                self.logged = true
                let layout = (0..<abl.count).map { "\(abl[$0].mNumberChannels)ch" }.joined(separator: ",")
                TapMain.note("first callback: \(abl.count) buffer(s) [\(layout)], using from #\(first)")
            }
            var mono: [Int16]
            if inter {
                let b = abl[abl.count - 1]
                let ch = max(1, Int(b.mNumberChannels))
                guard let p = b.mData?.assumingMemoryBound(to: Float32.self) else { return }
                let frames = Int(b.mDataByteSize) / (4 * ch)
                mono = [Int16](repeating: 0, count: frames)
                for f in 0..<frames {
                    var sum: Float32 = 0
                    for c in 0..<ch { sum += p[f * ch + c] }
                    mono[f] = TapSession.int16(sum / Float32(ch))
                }
            } else {
                let frames = Int(abl[first].mDataByteSize) / 4
                mono = [Int16](repeating: 0, count: frames)
                var ptrs: [UnsafeMutablePointer<Float32>] = []
                for i in first..<abl.count {
                    if let p = abl[i].mData?.assumingMemoryBound(to: Float32.self) { ptrs.append(p) }
                }
                guard !ptrs.isEmpty else { return }
                for f in 0..<frames {
                    var sum: Float32 = 0
                    for p in ptrs { sum += p[f] }
                    mono[f] = TapSession.int16(sum / Float32(ptrs.count))
                }
            }
            let data = mono.withUnsafeBufferPointer { Data(buffer: $0) }
            self.writer.async {
                do {
                    try FileHandle.standardOutput.write(contentsOf: data)
                } catch {
                    self.close()        // Python closed the pipe: it doesn't want any more
                    exit(0)
                }
            }
        }
        guard st == noErr, procID != nil else { return "couldn't attach to the tap (Core Audio error \(st))" }
        let s2 = AudioDeviceStart(aggID, procID)
        guard s2 == noErr else { return "couldn't start the tap (Core Audio error \(s2))" }
        return nil
    }

    static func int16(_ x: Float32) -> Int16 {
        Int16(max(-1, min(1, x)) * 32767)
    }

    func close() {
        lock.lock()
        defer { lock.unlock() }
        if closed { return }
        closed = true
        if aggID != kAudioObjectUnknown, let p = procID {
            AudioDeviceStop(aggID, p)
            AudioDeviceDestroyIOProcID(aggID, p)
        }
        if aggID != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(aggID) }
        if tapID != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tapID) }
    }
}
