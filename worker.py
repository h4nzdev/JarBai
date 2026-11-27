import time
from speaker import speak as play_voice
from PySide6.QtCore import QThread, Signal
from listener import listen
from wakeword import wait_for_wakeword
from brain import ask_jarbai


class JarbaiWorker(QThread):
    state_changed = Signal(str, str)
    audio_level = Signal(float)
    user_message = Signal(str)
    assistant_message = Signal(str)
    error_occurred = Signal(str)

    def speak(self, text):
        self.state_changed.emit("SPEAKING", "Delivering response...")
        self.assistant_message.emit(text)
        print("Jarbai:", text)
        play_voice(text, self.isInterruptionRequested)
        # Let speaker echo decay before opening the microphone.
        time.sleep(0.25)

    def run(self):
        failed = False
        try:
            self.speak( "All systems operational. Standing by, sir.")
            while not self.isInterruptionRequested():
                self.state_changed.emit("STANDBY", "Awaiting wake word: Hey Jarvis")
                if not wait_for_wakeword(self.isInterruptionRequested):
                    break
                if self.isInterruptionRequested():
                    break
                self.speak( "Yes, sir?")
                if self.isInterruptionRequested():
                    break
                self.state_changed.emit("LISTENING", "Capturing voice input...")
                question = listen(
                    on_level=self.audio_level.emit,
                    should_stop=self.isInterruptionRequested,
                    on_processing=lambda: self.state_changed.emit("THINKING", "Transcribing voice...")
                )
                if self.isInterruptionRequested():
                    break
                if not question:
                    continue
                print("You:", question)
                self.user_message.emit(question)
                if question.lower().strip(" .!?") in (
                    "exit", "goodbye", "shutdown jarbai", "shutdown jarvis"
                ):
                    self.speak( "Going offline. Goodbye, sir.")
                    break
                self.state_changed.emit("THINKING", "Processing request...")
                answer = ask_jarbai(question)
                if self.isInterruptionRequested():
                    break
                self.speak( answer)
        except Exception as error:
            failed = True
            print("Error:", error)
            self.error_occurred.emit(str(error))
            self.state_changed.emit("STANDBY", "System error. Check terminal.")
        finally:
            self.audio_level.emit(0.0)
            if not failed:
                self.state_changed.emit("STANDBY", "Assistant offline.")
