import SwiftUI

struct ChatView: View {
    @ObservedObject var session: AssistantSession
    @EnvironmentObject private var settings: SettingsStore
    @State private var showSettings = false
    @State private var pressStarted: Date?
    @State private var pressTask: Task<Void, Never>?
    @FocusState private var draftFocused: Bool

    var body: some View {
        ZStack {
            background
            VStack(spacing: 12) {
                header
                transcript
                orb
                hint
                composer
            }
            .padding(.horizontal, 18)
            .padding(.bottom, 8)
        }
        .sheet(isPresented: $showSettings) {
            SettingsView()
                .environmentObject(settings)
        }
    }

    private var background: some View {
        LinearGradient(
            colors: [Color(red: 0.03, green: 0.06, blue: 0.1), Theme.background],
            startPoint: .top,
            endPoint: .bottom
        )
        .ignoresSafeArea()
    }

    private var header: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text("ДЖАРВИС")
                    .font(.system(size: 13, weight: .semibold, design: .rounded))
                    .tracking(5)
                    .foregroundStyle(Theme.cyan)
                Text(session.statusTitle)
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                    .lineLimit(2)
            }
            Spacer()
            if session.phase == .thinking {
                Button("Отмена") { session.cancel() }
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.gold)
            }
            Button {
                session.toggleVoice(settings: settings)
            } label: {
                Image(systemName: settings.voiceEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                    .foregroundStyle(settings.voiceEnabled ? Theme.cyan : Theme.muted)
                    .frame(width: 40, height: 40)
            }
            .accessibilityLabel(settings.voiceEnabled ? "Выключить голос" : "Включить голос")
            Button {
                showSettings = true
            } label: {
                Image(systemName: "gearshape.fill")
                    .foregroundStyle(Theme.gold)
                    .frame(width: 40, height: 40)
            }
            .accessibilityLabel("Настройки")
        }
        .padding(.top, 8)
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    if session.messages.isEmpty {
                        Text("Нажмите на реактор и говорите. Или напишите сообщение ниже.")
                            .font(.callout)
                            .foregroundStyle(Theme.muted)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.top, 8)
                    }
                    ForEach(session.messages) { message in
                        bubble(message).id(message.id)
                    }
                }
                .padding(.vertical, 6)
            }
            .onChange(of: session.messages.count) { _, _ in
                if let last = session.messages.last {
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo(last.id, anchor: .bottom)
                    }
                }
            }
        }
        .frame(maxHeight: .infinity)
    }

    private func bubble(_ message: ChatMessage) -> some View {
        let mine = message.role == .user
        return Text(message.text)
            .font(.body)
            .foregroundStyle(message.role == .error ? Theme.danger : Theme.text)
            .textSelection(.enabled)
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .background(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(Theme.panel)
                    .overlay(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .stroke(border(message.role), lineWidth: 1)
                    )
            )
            .frame(maxWidth: .infinity, alignment: mine ? .trailing : .leading)
            .padding(mine ? .leading : .trailing, 36)
    }

    private func border(_ role: ChatMessage.Role) -> Color {
        switch role {
        case .user: return Theme.gold.opacity(0.7)
        case .assistant: return Theme.cyan.opacity(0.65)
        case .error: return Theme.danger.opacity(0.8)
        }
    }

    private var orb: some View {
        OrbView(phase: session.phase)
            .contentShape(Circle())
            .gesture(press)
            .accessibilityIdentifier("orb")
    }

    private var press: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { _ in
                guard pressStarted == nil else { return }
                pressStarted = Date()
                pressTask = Task { await session.beginPress() }
            }
            .onEnded { _ in
                let started = pressStarted ?? Date()
                let task = pressTask
                pressStarted = nil
                pressTask = nil
                let held = Date().timeIntervalSince(started) >= 0.4
                Task {
                    await task?.value
                    await session.endPress(held: held, settings: settings)
                }
            }
    }

    private var hint: some View {
        Text(session.phase == .listening ? "Говорите. Короткое нажатие отправит фразу." : "Короткое нажатие — говорить. Удержание — пока не отпустите.")
            .font(.caption)
            .foregroundStyle(Theme.muted)
            .multilineTextAlignment(.center)
    }

    private var composer: some View {
        HStack(spacing: 8) {
            TextField("Напишите Джарвису", text: $session.draft, axis: .vertical)
                .lineLimit(1...4)
                .textFieldStyle(.plain)
                .focused($draftFocused)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Theme.panel))
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(Theme.cyan.opacity(0.25), lineWidth: 1))
                .foregroundStyle(Theme.text)
            Button {
                draftFocused = false
                session.sendDraft(using: settings)
            } label: {
                Image(systemName: "paperplane.fill")
                    .foregroundStyle(Theme.background)
                    .frame(width: 44, height: 44)
                    .background(Circle().fill(session.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? Theme.muted : Theme.cyan))
            }
            .disabled(session.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || session.phase == .thinking)
            .accessibilityLabel("Отправить")
        }
    }
}
