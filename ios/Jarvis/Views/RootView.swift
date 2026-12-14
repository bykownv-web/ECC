import SwiftUI

struct RootView: View {
    @EnvironmentObject private var settings: SettingsStore
    @StateObject private var session = AssistantSession()

    var body: some View {
        ChatView(session: session)
            .onAppear { settings.loadIfNeeded() }
    }
}
