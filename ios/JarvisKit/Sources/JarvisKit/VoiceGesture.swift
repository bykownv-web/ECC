import Foundation

public enum ListenPhase: Equatable, Sendable {
    case idle
    case listening
    case thinking
    case speaking
}

public enum PressOutcome: Equatable, Sendable {
    case ignore
    case keepListening
    case stopAndSend
    case stopSpeech
}

public enum VoiceGesture {
    /// Short tap starts listening and leaves it on. A second short tap, or
    /// releasing a hold, stops and sends. Any press while a reply is spoken
    /// only stops the voice. Presses during a request are ignored.
    public static func endPress(phase: ListenPhase, wasListening: Bool, held: Bool) -> PressOutcome {
        if phase == .thinking {
            return .ignore
        }
        if phase == .speaking {
            return .stopSpeech
        }
        if held || wasListening {
            return .stopAndSend
        }
        return .keepListening
    }
}
