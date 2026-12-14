import Combine
import Foundation
import JarvisKit

struct ChatMessage: Identifiable, Codable, Equatable {
    enum Role: String, Codable {
        case user
        case assistant
        case error
    }

    var id: UUID
    var role: Role
    var text: String
    var date: Date

    init(id: UUID = UUID(), role: Role, text: String, date: Date = Date()) {
        self.id = id
        self.role = role
        self.text = text
        self.date = date
    }
}

@MainActor
final class AssistantSession: ObservableObject {
    @Published private(set) var messages: [ChatMessage] = []
    @Published private(set) var phase: ListenPhase = .idle
    @Published var draft = ""
    @Published private(set) var partial = ""

    let speech = SpeechInput()
    let speaker = SpeechOutput()
    private let client: JarvisClient
    private let defaults: UserDefaults
    private var inflight: Task<Void, Never>?
    private var originPhase: ListenPhase = .idle
    private var wasListening = false
    private var subscriptions = Set<AnyCancellable>()

    init(client: JarvisClient = .live(), defaults: UserDefaults = .standard) {
        self.client = client
        self.defaults = defaults
        messages = Self.loadHistory(defaults)
        speaker.onFinish = { [weak self] in
            guard let self, self.phase == .speaking else { return }
            self.phase = .idle
        }
        speech.$transcript
            .receive(on: DispatchQueue.main)
            .sink { [weak self] text in
                guard let self, self.speech.isListening else { return }
                self.partial = text
            }
            .store(in: &subscriptions)
    }

    var statusTitle: String {
        switch phase {
        case .idle: return partial.isEmpty ? "На связи" : partial
        case .listening: return partial.isEmpty ? "Слушаю" : partial
        case .thinking: return "Думаю"
        case .speaking: return "Говорю"
        }
    }

    func sendDraft(using settings: SettingsStore) {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        draft = ""
        guard !text.isEmpty else { return }
        inflight?.cancel()
        inflight = Task { await self.deliver(text, settings: settings) }
    }

    func beginPress() async {
        originPhase = phase
        if phase == .thinking {
            return
        }
        if phase == .speaking {
            speaker.stop()
            phase = .idle
            return
        }
        wasListening = speech.isListening
        if speech.isListening {
            return
        }
        do {
            try await speech.start()
            phase = .listening
            partial = ""
        } catch {
            phase = .idle
            append(.error, error.localizedDescription)
        }
    }

    func endPress(held: Bool, settings: SettingsStore) async {
        let outcome = VoiceGesture.endPress(phase: originPhase, wasListening: wasListening, held: held)
        switch outcome {
        case .ignore, .stopSpeech, .keepListening:
            return
        case .stopAndSend:
            guard speech.isListening || wasListening else { return }
            let text = speech.stop()
            partial = ""
            phase = .idle
            guard !text.isEmpty else {
                append(.error, "Не расслышал. Повторите или напишите текстом.")
                return
            }
            inflight?.cancel()
            inflight = Task { await self.deliver(text, settings: settings) }
        }
    }

    func cancel() {
        inflight?.cancel()
        inflight = nil
        if phase == .thinking {
            phase = .idle
            append(.error, "Запрос отменён.")
        }
    }

    func toggleVoice(settings: SettingsStore) {
        settings.voiceEnabled.toggle()
        settings.persist()
        if !settings.voiceEnabled {
            speaker.stop()
            if phase == .speaking {
                phase = .idle
            }
        }
    }

    private func deliver(_ text: String, settings: SettingsStore) async {
        if speech.isListening {
            _ = speech.stop()
            partial = ""
        }
        speaker.stop()
        append(.user, text)
        guard let endpoint = settings.resolvedEndpoint() else {
            phase = .idle
            append(.error, "Сначала укажите адрес сервера в настройках.")
            return
        }
        let token = settings.token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !token.isEmpty else {
            phase = .idle
            append(.error, "Сначала вставьте токен в настройках. Он есть в окне Джарвиса на компьютере.")
            return
        }
        phase = .thinking
        do {
            let reply = try await client.chat(baseURL: endpoint.baseURL, token: token, text: text)
            if Task.isCancelled { return }
            append(.assistant, reply)
            phase = settings.voiceEnabled ? .speaking : .idle
            speaker.speak(reply, enabled: settings.voiceEnabled)
            if !settings.voiceEnabled {
                phase = .idle
            }
        } catch is CancellationError {
            return
        } catch let error as JarvisClientError where error == .cancelled {
            return
        } catch {
            if Task.isCancelled { return }
            phase = .idle
            append(.error, JarvisClient.userMessage(for: error))
        }
    }

    private func append(_ role: ChatMessage.Role, _ text: String) {
        messages.append(ChatMessage(role: role, text: text))
        if messages.count > 80 {
            messages.removeFirst(messages.count - 80)
        }
        persistHistory()
    }

    private func persistHistory() {
        guard let data = try? JSONEncoder().encode(messages) else { return }
        defaults.set(data, forKey: Keys.history)
    }

    private static func loadHistory(_ defaults: UserDefaults) -> [ChatMessage] {
        guard let data = defaults.data(forKey: Keys.history),
              let stored = try? JSONDecoder().decode([ChatMessage].self, from: data) else {
            return []
        }
        return stored
    }

    private enum Keys {
        static let history = "jarvis.history"
    }
}
