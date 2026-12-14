import Foundation

public struct ParsedEndpoint: Equatable, Sendable {
    public var baseURL: URL
    public var token: String?

    public init(baseURL: URL, token: String?) {
        self.baseURL = baseURL
        self.token = token
    }
}

public enum EndpointError: Error, Equatable {
    case empty
    case invalid
}

public enum BackendEndpoint {
    /// Accepts `192.168.1.10:8765`, `http://…/api/`, and the desktop setup link
    /// `http://host:port/#t=<token>`. The token is only returned when the
    /// fragment actually carries `t`.
    public static func parse(_ raw: String) throws -> ParsedEndpoint {
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty {
            throw EndpointError.empty
        }
        if !text.contains("://") {
            text = "http://" + text
        }
        guard var parts = URLComponents(string: text) else {
            throw EndpointError.invalid
        }
        let scheme = parts.scheme?.lowercased() ?? ""
        guard scheme == "http" || scheme == "https" else {
            throw EndpointError.invalid
        }
        guard let host = parts.host, !host.isEmpty, !host.contains(" ") else {
            throw EndpointError.invalid
        }
        let token = tokenFromFragment(parts.fragment)
        parts.scheme = scheme
        parts.user = nil
        parts.password = nil
        parts.fragment = nil
        parts.query = nil
        parts.path = stripAPIPath(parts.path)
        guard let url = parts.url else {
            throw EndpointError.invalid
        }
        return ParsedEndpoint(baseURL: url, token: token)
    }

    public static func endpoint(_ base: URL, _ path: String) -> URL? {
        guard var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else {
            return nil
        }
        let trimmed = path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        parts.path = "/" + trimmed
        parts.query = nil
        parts.fragment = nil
        return parts.url
    }

    private static func stripAPIPath(_ path: String) -> String {
        var value = path
        if value.count > 1, value.hasSuffix("/") {
            value.removeLast()
        }
        let suffixes = ["/api/health", "/api/state", "/api/chat", "/api"]
        for suffix in suffixes where value == suffix || value.hasSuffix(suffix) {
            value = String(value.dropLast(suffix.count))
            break
        }
        if value == "/" {
            return ""
        }
        return value
    }

    private static func tokenFromFragment(_ fragment: String?) -> String? {
        guard let fragment, !fragment.isEmpty else { return nil }
        for piece in fragment.split(separator: "&") {
            let pair = piece.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            guard pair.count == 2, pair[0] == "t" else { continue }
            let decoded = String(pair[1]).removingPercentEncoding ?? String(pair[1])
            let token = decoded.trimmingCharacters(in: .whitespacesAndNewlines)
            if !token.isEmpty {
                return token
            }
        }
        return nil
    }
}
