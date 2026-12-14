import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var settings: SettingsStore
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("http://192.168.1.10:8765", text: $settings.backendURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .textContentType(.URL)
                    SecureField("Токен доступа", text: $settings.token)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .textContentType(.password)
                } header: {
                    Text("Сервер")
                } footer: {
                    Text("Можно вставить ссылку из окна Джарвиса целиком: токен после #t= подставится сам. Адрес 127.0.0.1 с телефона не открывается.")
                }

                Section {
                    Button {
                        Task { await settings.testConnection() }
                    } label: {
                        HStack {
                            Text("Проверить связь")
                            Spacer()
                            if settings.isTesting {
                                ProgressView()
                            }
                        }
                    }
                    .disabled(settings.isTesting)
                    if !settings.connectionMessage.isEmpty {
                        Text(settings.connectionMessage)
                            .font(.footnote)
                            .foregroundStyle(settings.connectionOK == true ? Theme.cyan : Theme.danger)
                    }
                    if !settings.keychainWarning.isEmpty {
                        Text(settings.keychainWarning)
                            .font(.footnote)
                            .foregroundStyle(Theme.danger)
                    }
                }

                Section("Голос") {
                    Toggle("Озвучивать ответы", isOn: $settings.voiceEnabled)
                    Text("Говорит встроенный русский голос iPhone. Если есть мужской, берётся он. Запись микрофона распознаётся на телефоне и на сервер уходит уже текст.")
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }

                Section {
                    Text("Версия \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "1.0.0")")
                        .foregroundStyle(Theme.muted)
                }
            }
            .scrollContentBackground(.hidden)
            .background(Theme.background)
            .navigationTitle("Настройки")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Готово") {
                        settings.persist()
                        dismiss()
                    }
                }
            }
        }
        .preferredColorScheme(.dark)
        .onAppear { settings.loadIfNeeded() }
        .onDisappear { settings.persist() }
    }
}
