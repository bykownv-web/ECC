import XCTest
@testable import JarvisKit

final class BackendEndpointTests: XCTestCase {
    func testHostAndPortBecomeHTTP() throws {
        let parsed = try BackendEndpoint.parse("192.168.1.20:8765")
        XCTAssertEqual(parsed.baseURL.absoluteString, "http://192.168.1.20:8765")
        XCTAssertNil(parsed.token)
    }

    func testStripsAPISuffixAndSlash() throws {
        let parsed = try BackendEndpoint.parse("http://10.0.0.2:8765/api/")
        XCTAssertEqual(parsed.baseURL.absoluteString, "http://10.0.0.2:8765")
    }

    func testStripsConcreteAPIPaths() throws {
        let parsed = try BackendEndpoint.parse("https://jarvis.example.com/api/health")
        XCTAssertEqual(parsed.baseURL.absoluteString, "https://jarvis.example.com")
    }

    func testSetupLinkExtractsToken() throws {
        let parsed = try BackendEndpoint.parse("http://100.64.0.2:8765/#t=abcDEF1234567890xyzTOKEN")
        XCTAssertEqual(parsed.baseURL.absoluteString, "http://100.64.0.2:8765")
        XCTAssertEqual(parsed.token, "abcDEF1234567890xyzTOKEN")
    }

    func testKeepsExistingTokenWhenFragmentHasNone() throws {
        let parsed = try BackendEndpoint.parse("http://10.0.0.8:8765")
        XCTAssertNil(parsed.token)
    }

    func testRejectsEmptyAndGarbage() {
        XCTAssertThrowsError(try BackendEndpoint.parse("   ")) { error in
            XCTAssertEqual(error as? EndpointError, .empty)
        }
        XCTAssertThrowsError(try BackendEndpoint.parse("ftp://files.example.com")) { error in
            XCTAssertEqual(error as? EndpointError, .invalid)
        }
    }

    func testChatURL() throws {
        let base = try BackendEndpoint.parse("http://10.1.1.1:8765").baseURL
        let url = BackendEndpoint.endpoint(base, "api/chat")
        XCTAssertEqual(url?.absoluteString, "http://10.1.1.1:8765/api/chat")
    }
}

final class JarvisClientDecodingTests: XCTestCase {
    func testHealthAndReply() throws {
        let health = try JarvisClient.decodeHealth(Data(#"{"ok":true,"version":"1.1.0"}"#.utf8))
        XCTAssertEqual(health, HealthStatus(ok: true, version: "1.1.0"))
        XCTAssertEqual(try JarvisClient.decodeReply(Data(#"{"reply":" Нашёл закупку "}"#.utf8)), "Нашёл закупку")
        XCTAssertEqual(try JarvisClient.decodeReply(Data(#"{"reply":"  "}"#.utf8)), "Готово.")
    }

    func testFastAPIDetails() {
        let text = Data(#"{"detail":"Нужен токен доступа."}"#.utf8)
        XCTAssertEqual(JarvisClient.serverDetail(from: text), "Нужен токен доступа.")
        let list = Data(#"{"detail":[{"msg":"field required"},{"msg":"too long"}]}"#.utf8)
        XCTAssertEqual(JarvisClient.serverDetail(from: list), "field required too long")
        XCTAssertEqual(JarvisClient.classify(status: 401, data: text), .unauthorized("Нужен токен доступа."))
        XCTAssertEqual(JarvisClient.classify(status: 422, data: list), .http(422, "field required too long"))
        XCTAssertNil(JarvisClient.classify(status: 200, data: Data("{}".utf8)))
    }

    func testChatRequestCarriesBearerAndJSON() throws {
        let url = try XCTUnwrap(URL(string: "http://10.0.0.2:8765/api/chat"))
        let body = Data(#"{"text":"привет"}"#.utf8)
        let request = JarvisClient.makeRequest(url: url, method: "POST", token: "  secret-token  ", body: body, timeout: 30)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer secret-token")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json; charset=utf-8")
        XCTAssertEqual(request.httpBody, body)
        XCTAssertEqual(request.timeoutInterval, 30)
    }

    func testTransportMessagesStayInRussian() {
        XCTAssertTrue(JarvisClient.userMessage(for: JarvisClientError.transport(.notConnectedToInternet)).contains("Нет сети"))
        XCTAssertTrue(JarvisClient.userMessage(for: JarvisClientError.transport(.cannotConnectToHost)).contains("127.0.0.1"))
        XCTAssertTrue(JarvisClient.userMessage(for: JarvisClientError.malformed).contains("Джарвиса"))
        XCTAssertEqual(JarvisClient.userMessage(for: JarvisClientError.cancelled), "Запрос отменён.")
    }

    func testMalformedHealth() {
        XCTAssertThrowsError(try JarvisClient.decodeHealth(Data("not-json".utf8)))
    }
}

final class VoiceGestureTests: XCTestCase {
    func testShortTapArmsListening() {
        XCTAssertEqual(VoiceGesture.endPress(phase: .idle, wasListening: false, held: false), .keepListening)
    }

    func testSecondTapAndHoldSend() {
        XCTAssertEqual(VoiceGesture.endPress(phase: .listening, wasListening: true, held: false), .stopAndSend)
        XCTAssertEqual(VoiceGesture.endPress(phase: .listening, wasListening: false, held: true), .stopAndSend)
    }

    func testThinkingIgnoresAndSpeechTapStopsVoice() {
        XCTAssertEqual(VoiceGesture.endPress(phase: .thinking, wasListening: false, held: true), .ignore)
        XCTAssertEqual(VoiceGesture.endPress(phase: .speaking, wasListening: false, held: false), .stopSpeech)
        XCTAssertEqual(VoiceGesture.endPress(phase: .speaking, wasListening: false, held: true), .stopSpeech)
    }
}
