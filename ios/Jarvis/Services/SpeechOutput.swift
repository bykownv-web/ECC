import AVFoundation
import Foundation

@MainActor
final class SpeechOutput: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    @Published private(set) var isSpeaking = false
    var onFinish: (() -> Void)?

    private let synthesizer = AVSpeechSynthesizer()

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func speak(_ text: String, enabled: Bool) {
        stop()
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard enabled, !trimmed.isEmpty else {
            onFinish?()
            return
        }
        let spoken = trimmed.count > 3000 ? String(trimmed.prefix(3000)) : trimmed
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
        try? session.setActive(true, options: .notifyOthersOnDeactivation)
        let utterance = AVSpeechUtterance(string: spoken)
        utterance.voice = russianMaleVoice()
        utterance.rate = AVSpeechUtteranceDefaultSpeechRate * 0.96
        isSpeaking = true
        synthesizer.speak(utterance)
    }

    func stop() {
        if synthesizer.isSpeaking {
            synthesizer.stopSpeaking(at: .immediate)
        }
        isSpeaking = false
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in
            self.finishIfCurrent()
        }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        Task { @MainActor in
            self.isSpeaking = false
        }
    }

    private func finishIfCurrent() {
        isSpeaking = false
        onFinish?()
    }

    private func russianMaleVoice() -> AVSpeechSynthesisVoice? {
        let voices = AVSpeechSynthesisVoice.speechVoices()
        if let male = voices.first(where: { $0.language.hasPrefix("ru") && $0.gender == .male }) {
            return male
        }
        if let russian = voices.first(where: { $0.language.hasPrefix("ru") }) {
            return russian
        }
        return AVSpeechSynthesisVoice(language: "ru-RU")
    }
}
