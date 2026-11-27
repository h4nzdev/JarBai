
import os
import time
import numpy as np
import sounddevice as sd

from collections import deque
from scipy.io.wavfile import write
from io import BytesIO
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# Audio configuration
SAMPLE_RATE = 16000
CHUNK_DURATION = 0.03
CHUNK_SIZE = int(SAMPLE_RATE * CHUNK_DURATION)

SILENCE_DURATION = 0.7
START_TIMEOUT = 5
MAX_DURATION = 20

# More accurate speech recognition model
MODEL = "whisper-large-v3"


def get_volume(audio):
    samples = audio.astype(np.float32)
    return float(np.sqrt(np.mean(samples ** 2)))


def listen(level_callback=None, should_stop=None):

    frames = []
    pre_buffer = deque(maxlen=10)

    speech_started = False
    last_speech = None
    speech_start = None
    noise_samples = []

    try:

        with sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=CHUNK_SIZE,
            channels=1,
            dtype="int16"
        ) as stream:

            # Calibrate background noise
            print("Calibrating microphone...")

            for _ in range(10):

                audio, _ = stream.read(CHUNK_SIZE)

                samples = np.frombuffer(
                    audio, dtype=np.int16
                )

                noise_samples.append(get_volume(samples))
                pre_buffer.append(samples.copy())

            noise_floor = np.median(noise_samples)

            threshold = max(
                100,
                min(800, noise_floor * 3)
            )

            print(f"Noise floor: {noise_floor:.0f}")
            print(f"Speech threshold: {threshold:.0f}")
            print("Jarbai is listening...")

            start_time = time.monotonic()

            while True:

                if should_stop and should_stop():
                    return ""

                audio, _ = stream.read(CHUNK_SIZE)

                samples = np.frombuffer(
                    audio,
                    dtype=np.int16
                ).copy()

                volume = get_volume(samples)
                now = time.monotonic()

                # Update UI waveform
                if level_callback:
                    level_callback(
                        min(1.0, volume / 3000)
                    )

                if not speech_started:

                    pre_buffer.append(samples)

                    if volume > threshold:

                        speech_started = True
                        speech_start = now
                        last_speech = now

                        frames.extend(pre_buffer)

                        print("Speech detected!")

                    elif now - start_time > START_TIMEOUT:

                        print("No speech detected.")
                        return ""

                else:

                    frames.append(samples)

                    if volume > threshold:
                        last_speech = now

                    # Stop when the user finishes speaking
                    if now - last_speech >= SILENCE_DURATION:
                        break

                    # Prevent unlimited recording
                    if now - speech_start >= MAX_DURATION:
                        break

        if not frames:
            return ""

        # Combine recorded audio
        audio = np.concatenate(frames)

        duration = len(audio) / SAMPLE_RATE

        # Ignore very short recordings
        if duration < 0.5:
            return ""

        audio_file = BytesIO()

        write(audio_file, SAMPLE_RATE, audio)
        audio_file.seek(0)

        print(f"Recorded: {duration:.2f}s")
        print("Transcribing voice...")

        started = time.perf_counter()

        transcription = client.audio.transcriptions.create(
            file=("recording.wav", audio_file.read()),
            model=MODEL,
            language="en",
            temperature=0.0
        )

        elapsed = time.perf_counter() - started

        print(f"Transcription time: {elapsed:.2f}s")

        return transcription.text.strip()

    finally:

        if level_callback:
            level_callback(0.0)


# Test independently
if __name__ == "__main__":

    result = listen()
    print("You said:", result)
