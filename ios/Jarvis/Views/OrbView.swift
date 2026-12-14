import JarvisKit
import SwiftUI

struct OrbView: View {
    var phase: ListenPhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: reduceMotion ? 0.8 : 1.0 / 30.0, paused: false)) { timeline in
            let time = timeline.date.timeIntervalSinceReferenceDate
            ZStack {
                Circle()
                    .fill(RadialGradient(
                        colors: [Theme.cyan.opacity(glow), .clear],
                        center: .center,
                        startRadius: 10,
                        endRadius: 140
                    ))
                    .frame(width: 280, height: 280)
                    .scaleEffect(pulse(time))

                arc(time: time, diameter: 214, width: 1.4, trim: 1, speed: 0, color: Theme.cyan.opacity(0.28))
                arc(time: time, diameter: 196, width: 3.2, trim: 0.62, speed: spin, color: Theme.cyan)
                arc(time: time, diameter: 164, width: 2.2, trim: 0.38, speed: -spin * 1.35, color: Theme.gold)
                arc(time: time, diameter: 132, width: 1.5, trim: 0.22, speed: spin * 0.7, color: Theme.cyan.opacity(0.8))

                Circle()
                    .fill(RadialGradient(
                        colors: [.white, Theme.cyan, Theme.cyan.opacity(0.15)],
                        center: .center,
                        startRadius: 1,
                        endRadius: 46
                    ))
                    .frame(width: 92, height: 92)
                    .scaleEffect(0.92 + corePulse(time))
                    .shadow(color: Theme.cyan.opacity(0.85), radius: phase == .thinking ? 24 : 14)
            }
            .frame(width: 260, height: 260)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityName)
        .accessibilityAddTraits(.isButton)
    }

    private var spin: Double {
        if reduceMotion { return 0 }
        switch phase {
        case .idle: return 0.22
        case .listening: return 0.9
        case .thinking: return 2.1
        case .speaking: return 1.25
        }
    }

    private var glow: Double {
        switch phase {
        case .idle: return 0.18
        case .listening: return 0.38
        case .thinking: return 0.5
        case .speaking: return 0.42
        }
    }

    private var accessibilityName: String {
        switch phase {
        case .idle: return "Реактор. Нажмите, чтобы говорить"
        case .listening: return "Слушаю. Нажмите ещё раз, чтобы отправить"
        case .thinking: return "Джарвис думает"
        case .speaking: return "Джарвис говорит. Нажмите, чтобы замолчать"
        }
    }

    private func pulse(_ time: TimeInterval) -> CGFloat {
        let speed: Double = phase == .listening ? 5.5 : (phase == .speaking ? 4.2 : 1.6)
        return 1 + CGFloat(sin(time * speed)) * (phase == .idle ? 0.025 : 0.05)
    }

    private func corePulse(_ time: TimeInterval) -> CGFloat {
        let speed: Double = phase == .thinking ? 7 : 2.4
        return CGFloat(sin(time * speed)) * 0.06 + 0.06
    }

    private func arc(time: TimeInterval, diameter: CGFloat, width: CGFloat, trim: CGFloat, speed: Double, color: Color) -> some View {
        Circle()
            .trim(from: 0, to: trim)
            .stroke(color, style: StrokeStyle(lineWidth: width, lineCap: .round))
            .frame(width: diameter, height: diameter)
            .rotationEffect(.degrees(time * speed * 80))
    }
}
