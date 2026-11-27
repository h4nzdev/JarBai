
import time
import sounddevice as sd
import numpy as np
from openwakeword.model import Model

# Wake word configuration
SAMPLE_RATE = 16000
BLOCK_SIZE = 1280

# Lower threshold = more sensitive detection
THRESHOLD = 0.15

# Set to True to display microphone diagnostics
DEBUG = True

model = Model(
    wakeword_models=["hey_jarvis"],
    inference_framework="onnx"
)


def wait_for_wakeword(should_stop=None):

    model.reset()

    print("\nStandby: Say 'Hey Jarvis'")

    device = sd.query_devices(kind="input")
    print("Microphone:", device["name"])

    last_log = time.monotonic()
    peak_score = 0.0
    peak_volume = 0.0

    with sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        blocksize=BLOCK_SIZE,
        dtype="int16",
        channels=1
    ) as stream:

        while True:

            if should_stop and should_stop():
                return False

            audio, overflow = stream.read(BLOCK_SIZE)

            if overflow:
                print("Warning: Microphone buffer overflow.")

            audio_data = np.frombuffer(
                audio,
                dtype=np.int16
            )

            # Measure microphone loudness
            samples = audio_data.astype(np.float32)
            volume = np.sqrt(np.mean(samples ** 2))

            # Detect wake word
            predictions = model.predict(audio_data)

            score = max(
                predictions.values(),
                default=0.0
            )

            peak_score = max(peak_score, score)
            peak_volume = max(peak_volume, volume)

            # Display diagnostics every second
            if DEBUG and time.monotonic() - last_log >= 1:

                print(
                    f"Mic: {peak_volume:.0f} | "
                    f"Confidence: {peak_score:.3f}"
                )

                peak_score = 0.0
                peak_volume = 0.0
                last_log = time.monotonic()

            # Activate Jarbai
            if score >= THRESHOLD:

                print(
                    f"Wake word detected! "
                    f"Confidence: {score:.3f}"
                )

                return True


if __name__ == "__main__":
    try:
        wait_for_wakeword()
    except KeyboardInterrupt:
        print("\nListener stopped.")
