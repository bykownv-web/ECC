import Foundation
import JarvisKit

@MainActor
final class SettingsStore: ObservableObject {
    @Published var backendURL: String = ""
    @Published var token: String = ""
    @Published var voiceEnabled: Bool = true
    @Published var connectionMessage: String = ""
    @Published var connectionOK: Bool?
    @Published var isTesting = false
    @Published var keychainWarning: String = ""

    private let defaults: UserDefaults
    private let client: JarvisClient
    private var loaded = false

    init(defaults: UserDefaults = .standard, client: JarvisClient = .live()) {
        self.defaults = defaults
        self.client = client
    }

    func loadIfNeeded() {
        guard !loaded else { return }
        loaded = true
        backendURL = defaults.string(forKey: Keys.url) ?? ""
        if defaults.object(forKey: Keys.voice) == nil {
            voiceEnabled = true
        } else {
            voiceEnabled = defaults.bool(forKey: Keys.voice)
        }
        token = KeychainStore.load()
    }

    func persist() {
        let trimmedURL = backendURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if let parsed = try? BackendEndpoint.parse(trimmedURL) {
            backendURL = parsed.baseURL.absoluteString
            if let extracted = parsed.token, !extracted.isEmpty {
                token = extracted
            }
        } else {
            backendURL = trimmedURL
        }
        token = token.trimmingCharacters(in: .whitespacesAndNewlines)
        defaults.set(backendURL, forKey: Keys.url)
        defaults.set(voiceEnabled, forKey: Keys.voice)
        keychainWarning = ""
        if token.isEmpty {
            KeychainStore.delete()
            return
        }
        do {
            try KeychainStore.save(token)
        } catch {
            keychainWarning = "Не удалось записать токен в Связку ключей. Проверьте код-пароль iPhone и повторите."
        }
    }

    func resolvedEndpoint() -> ParsedEndpoint? {
        persist()
        return try? BackendEndpoint.parse(backendURL)
    }

    func testConnection() async {
        persist()
        guard let endpoint = try? BackendEndpoint.parse(backendURL) else {
            connectionOK = false
            connectionMessage = backendURL.isEmpty
                ? "Укажите адрес сервера, например http://192.168.1.10:8765."
                : "Адрес не похож на ссылку. Нужен вид http://192.168.1.10:8765."
            return
        }
        isTesting = true
        defer { isTesting = false }
        let report = await client.testConnection(baseURL: endpoint.baseURL, token: token)
        connectionOK = report.ok
        connectionMessage = report.message
    }

    private enum Keys {
        static let url = "jarvis.backendURL"
        static let voice = "jarvis.voiceEnabled"
    }
}
