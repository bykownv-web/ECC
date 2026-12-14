import AVFoundation
import Foundation
import Speech

enum SpeechInputError: LocalizedError {
    case speechDenied
    case micDenied
    case unavailable
    case audio

    var errorDescription: String? {
        switch self {
        case .speechDenied:
            return "Нет доступа к распознаванию речи. Разрешите его в Настройках iPhone."
        case .micDenied:
            return "Нет доступа к микрофону. Разрешите его в Настройках iPhone."
        case .unavailable:
            return "Русское распознавание сейчас недоступно. Напишите текстом или включите диктовку в Настройках."
        case .audio:
            return "Не удалось включить микрофон. Закройте другие приложения, которые его заняли."
        }
    }
}

@MainActor
final class SpeechInput: ObservableObject {
    @Published private(set) var transcript = ""
    @Published private(set) var isListening = false

    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "ru-RU"))
    private let engine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var tapInstalled = false

    func start() async throws {
        stopEngine()
        transcript = ""
        let speechStatus = await requestSpeechAuthorization()
        guard speechStatus == .authorized else { throw SpeechInputError.speechDenied }
        let mic = await AVAudioApplication.requestRecordPermission()
        guard mic else { throw SpeechInputError.micDenied }
        guard let recognizer, recognizer.isAvailable else { throw SpeechInputError.unavailable }

        let session = AVAudioSession.sharedInstance()
        do {
            try session.setCategory(.playAndRecord, mode: .measurement, options: [.duckOthers, .defaultToSpeaker, .allowBluetoothHFP])
            try session.setActive(true, options: .notifyOthersOnDeactivation)
        } catch {
            throw SpeechInputError.audio
        }

        let recognition = SFSpeechAudioBufferRecognitionRequest()
        recognition.shouldReportPartialResults = true
        if recognizer.supportsOnDeviceRecognition {
            recognition.requiresOnDeviceRecognition = true
        }
        request = recognition

        engine.prepare()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw SpeechInputError.unavailable
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak recognition] buffer, _ in
            recognition?.append(buffer)
        }
        tapInstalled = true
        do {
            try engine.start()
        } catch {
            removeTap()
            throw SpeechInputError.audio
        }
        isListening = true
        task = recognizer.recognitionTask(with: recognition) { [weak self] result, _ in
            guard let result else { return }
            let text = result.bestTranscription.formattedString
            Task { @MainActor in
                self?.transcript = text
            }
        }
    }

    @discardableResult
    func stop() -> String {
        let text = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        stopEngine()
        return text
    }

    private func stopEngine() {
        if engine.isRunning {
            engine.stop()
        }
        removeTap()
        request?.endAudio()
        task?.cancel()
        request = nil
        task = nil
        isListening = false
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func removeTap() {
        guard tapInstalled else { return }
        engine.inputNode.removeTap(onBus: 0)
        tapInstalled = false
    }

    private func requestSpeechAuthorization() async -> SFSpeechRecognizerAuthorizationStatus {
        await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { status in
                continuation.resume(returning: status)
            }
        }
    }
}
