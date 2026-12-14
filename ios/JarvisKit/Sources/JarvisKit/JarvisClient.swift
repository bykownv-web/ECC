import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public struct HealthStatus: Equatable, Sendable {
    public var ok: Bool
    public var version: String

    public init(ok: Bool, version: String) {
        self.ok = ok
        self.version = version
    }
}

public struct ServerState: Equatable, Sendable {
    public var version: String
    public var ai: String

    public init(version: String, ai: String) {
        self.version = version
        self.ai = ai
    }
}

public struct ConnectionReport: Equatable, Sendable {
    public var ok: Bool
    public var message: String

    public init(ok: Bool, message: String) {
        self.ok = ok
        self.message = message
    }
}

public enum JarvisClientError: Error, Equatable {
    case unauthorized(String)
    case http(Int, String)
    case transport(URLError.Code)
    case malformed
    case cancelled
}

public struct JarvisClient: Sendable {
    public var session: URLSession
    public var chatTimeout: TimeInterval
    public var probeTimeout: TimeInterval

    public init(session: URLSession, chatTimeout: TimeInterval = 180, probeTimeout: TimeInterval = 12) {
        self.session = session
        self.chatTimeout = chatTimeout
        self.probeTimeout = probeTimeout
    }

    public static func live() -> JarvisClient {
        let configuration = URLSessionConfiguration.ephemeral
        #if canImport(Darwin)
        configuration.waitsForConnectivity = false
        #endif
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        configuration.timeoutIntervalForRequest = 180
        configuration.timeoutIntervalForResource = 190
        return JarvisClient(session: URLSession(configuration: configuration))
    }

    public func testConnection(baseURL: URL, token: String) async -> ConnectionReport {
        let health: HealthStatus
        do {
            health = try await self.health(baseURL: baseURL)
        } catch {
            return ConnectionReport(ok: false, message: JarvisClient.userMessage(for: error))
        }
        let version = health.version.isEmpty ? "неизвестна" : health.version
        guard health.ok || !health.version.isEmpty else {
            return ConnectionReport(ok: false, message: "Сервер ответил, но не подтвердил, что это Джарвис.")
        }
        let trimmed = token.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            return ConnectionReport(
                ok: true,
                message: "Сервер отвечает, версия \(version). Вставьте токен из окна Джарвиса, чтобы отправлять запросы."
            )
        }
        if trimmed.count < 24 {
            return ConnectionReport(
                ok: false,
                message: "Сервер на связи (версия \(version)), но токен короче 24 символов. Скопируйте его целиком."
            )
        }
        do {
            let state = try await self.state(baseURL: baseURL, token: trimmed)
            let model = state.ai.isEmpty ? "" : " Модель: \(state.ai)."
            let reported = state.version.isEmpty ? version : state.version
            return ConnectionReport(ok: true, message: "Связь есть. Версия \(reported).\(model)")
        } catch let JarvisClientError.unauthorized(detail) {
            let extra = detail.isEmpty ? "" : " \(detail)"
            return ConnectionReport(ok: false, message: "Сервер доступен (версия \(version)), но токен не подошёл.\(extra)")
        } catch {
            return ConnectionReport(ok: false, message: JarvisClient.userMessage(for: error))
        }
    }

    public func health(baseURL: URL) async throws -> HealthStatus {
        let data = try await send(baseURL: baseURL, path: "api/health", method: "GET", token: nil, body: nil, timeout: probeTimeout)
        return try Self.decodeHealth(data)
    }

    public func state(baseURL: URL, token: String) async throws -> ServerState {
        let data = try await send(baseURL: baseURL, path: "api/state", method: "GET", token: token, body: nil, timeout: probeTimeout)
        return try Self.decodeState(data)
    }

    public func chat(baseURL: URL, token: String, text: String) async throws -> String {
        let payload = try JSONSerialization.data(withJSONObject: ["text": text])
        let data = try await send(
            baseURL: baseURL,
            path: "api/chat",
            method: "POST",
            token: token,
            body: payload,
            timeout: chatTimeout
        )
        return try Self.decodeReply(data)
    }

    public static func userMessage(for error: Error) -> String {
        if error is CancellationError {
            return "Запрос отменён."
        }
        guard let error = error as? JarvisClientError else {
            return "Не удалось связаться с Джарвисом."
        }
        switch error {
        case let .unauthorized(detail):
            return detail.isEmpty ? "Нужен верный токен доступа." : detail
        case let .http(status, detail):
            if detail.isEmpty {
                return "Сервер ответил ошибкой \(status)."
            }
            return detail
        case let .transport(code):
            return transportMessage(code)
        case .malformed:
            return "Сервер прислал ответ, который не похож на API Джарвиса. Проверьте адрес: нужен корень, например http://192.168.1.10:8765."
        case .cancelled:
            return "Запрос отменён."
        }
    }

    public static func makeRequest(url: URL, method: String, token: String?, body: Data?, timeout: TimeInterval) -> URLRequest {
        var request = URLRequest(url: url, timeoutInterval: timeout)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Jarvis-iOS/1.0", forHTTPHeaderField: "User-Agent")
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if let token {
            let trimmed = token.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                request.setValue("Bearer \(trimmed)", forHTTPHeaderField: "Authorization")
            }
        }
        if let body {
            request.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        return request
    }

    public static func classify(status: Int, data: Data) -> JarvisClientError? {
        guard !(200..<300).contains(status) else { return nil }
        let detail = serverDetail(from: data) ?? ""
        if status == 401 || status == 403 {
            return .unauthorized(detail)
        }
        return .http(status, detail)
    }

    public static func decodeHealth(_ data: Data) throws -> HealthStatus {
        guard let object = jsonObject(data) else { throw JarvisClientError.malformed }
        let ok = object["ok"] as? Bool ?? false
        let version = object["version"] as? String ?? ""
        if !ok && version.isEmpty {
            throw JarvisClientError.malformed
        }
        return HealthStatus(ok: ok, version: version)
    }

    public static func decodeState(_ data: Data) throws -> ServerState {
        guard let object = jsonObject(data) else { throw JarvisClientError.malformed }
        return ServerState(
            version: object["version"] as? String ?? "",
            ai: object["ai"] as? String ?? ""
        )
    }

    public static func decodeReply(_ data: Data) throws -> String {
        guard let object = jsonObject(data) else { throw JarvisClientError.malformed }
        let reply = (object["reply"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return reply.isEmpty ? "Готово." : reply
    }

    public static func serverDetail(from data: Data) -> String? {
        guard let object = jsonObject(data) else { return nil }
        if let detail = object["detail"] as? String {
            let trimmed = detail.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? nil : trimmed
        }
        if let items = object["detail"] as? [[String: Any]] {
            let messages = items.compactMap { $0["msg"] as? String }
            let joined = messages.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
            return joined.isEmpty ? nil : joined
        }
        return nil
    }

    private func send(
        baseURL: URL,
        path: String,
        method: String,
        token: String?,
        body: Data?,
        timeout: TimeInterval
    ) async throws -> Data {
        guard let url = BackendEndpoint.endpoint(baseURL, path) else {
            throw JarvisClientError.malformed
        }
        let request = Self.makeRequest(url: url, method: method, token: token, body: body, timeout: timeout)
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError {
            if error.code == .cancelled {
                throw JarvisClientError.cancelled
            }
            throw JarvisClientError.transport(error.code)
        } catch is CancellationError {
            throw JarvisClientError.cancelled
        }
        guard let http = response as? HTTPURLResponse else {
            throw JarvisClientError.malformed
        }
        if data.count > 2_000_000 {
            throw JarvisClientError.malformed
        }
        if let failure = Self.classify(status: http.statusCode, data: data) {
            throw failure
        }
        if looksLikeHTML(data) {
            throw JarvisClientError.malformed
        }
        return data
    }

    private static func jsonObject(_ data: Data) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    private func looksLikeHTML(_ data: Data) -> Bool {
        let prefix = String(data: data.prefix(64), encoding: .utf8)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased() ?? ""
        return prefix.hasPrefix("<!doctype") || prefix.hasPrefix("<html")
    }

    private static func transportMessage(_ code: URLError.Code) -> String {
        switch code {
        case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed:
            return "Нет сети. Проверьте Wi-Fi или Tailscale и повторите."
        case .timedOut:
            return "Сервер не ответил вовремя. Джарвис мог задуматься дольше обычного — повторите или проверьте, что компьютер не уснул."
        case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed:
            return "Не удалось открыть адрес. Для телефона нужен IP компьютера в Wi-Fi или Tailscale, не 127.0.0.1, и сервер должен слушать 0.0.0.0."
        case .secureConnectionFailed, .serverCertificateUntrusted, .appTransportSecurityRequiresSecureConnection:
            return "Сбой HTTPS. Домашний Джарвис отвечает по обычному http://."
        case .cancelled:
            return "Запрос отменён."
        default:
            return "Сеть недоступна (\(code.rawValue)). Проверьте адрес сервера и что телефон видит компьютер."
        }
    }
}
