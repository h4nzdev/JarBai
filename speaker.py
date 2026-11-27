import asyncio
import os
import tempfile
import time
import edge_tts
import pygame

VOICE = 'en-GB-RyanNeural'
RATE = '-5%'
PITCH = '-10Hz'


async def generate_voice(text, filename):
    await edge_tts.Communicate(text, VOICE, rate=RATE, pitch=PITCH).save(filename)


def speak(text, should_stop=None):
    if not pygame.mixer.get_init():
        pygame.mixer.init()
    with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as temp:
        filename = temp.name
    try:
        asyncio.run(asyncio.wait_for(generate_voice(text, filename), timeout=30))
        if should_stop and should_stop():
            return
        pygame.mixer.music.load(filename)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            if should_stop and should_stop():
                break
            time.sleep(0.05)
    finally:
        pygame.mixer.music.stop()
        pygame.mixer.music.unload()
        if os.path.exists(filename):
            os.remove(filename)


if __name__ == '__main__':
    speak('All systems operational, sir.')
