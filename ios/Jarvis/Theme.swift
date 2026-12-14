import SwiftUI

enum Theme {
    static let background = Color(red: 0.02, green: 0.031, blue: 0.055)
    static let cyan = Color(red: 0.30, green: 0.88, blue: 1.0)
    static let gold = Color(red: 0.90, green: 0.72, blue: 0.38)
    static let text = Color(red: 0.91, green: 0.96, blue: 1.0)
    static let muted = Color(red: 0.55, green: 0.66, blue: 0.74)
    static let danger = Color(red: 1.0, green: 0.38, blue: 0.45)
    static let panel = Color.white.opacity(0.05)
}

enum AppIdentity {
    static let displayName = "Джарвис"
    static let bundleIdentifier = "com.bykownv.jarvis"
}

/// Anchor so tests can read the app bundle that contains this type.
final class BundleProbe {}
