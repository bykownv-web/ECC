import XCTest
@testable import Jarvis

final class AppSmokeTests: XCTestCase {
    func testIdentityMatchesBundle() {
        XCTAssertEqual(AppIdentity.displayName, "Джарвис")
        XCTAssertEqual(AppIdentity.bundleIdentifier, "com.bykownv.jarvis")
        let bundle = Bundle(for: BundleProbe.self)
        XCTAssertEqual(bundle.bundleIdentifier, AppIdentity.bundleIdentifier)
        XCTAssertEqual(bundle.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String, "Джарвис")
        XCTAssertNotNil(bundle.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription"))
        XCTAssertNotNil(bundle.object(forInfoDictionaryKey: "NSSpeechRecognitionUsageDescription"))
    }
}
