"""Run with the optional Piper environment. Only validated PCM goes to stdout."""
import io
import sys
import wave


def render(voice, text):
    import numpy as np
    from piper_tts import SynthesisConfig

    settings = SynthesisConfig(length_scale=1.18, sentence_silence=0.23)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        voice.synthesize_wav(text, output, syn_config=settings)
    buffer.seek(0)
    with wave.open(buffer) as source:
        if source.getparams()[:3] != (1, 2, 22050):
            raise ValueError("Unexpected voice format")
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(float)
    peak = np.max(np.abs(samples))
    if not peak:
        raise ValueError("Silent output")
    # Match the listening sample's RMS level without clipping louder peaks.
    gain = min(2946 / np.sqrt(np.mean(samples ** 2)), 32767 / peak)
    return np.round(samples * gain).astype("<i2").tobytes()


def main():
    from piper_tts import PiperVoice

    voice = PiperVoice.load(sys.argv[1])
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    while header := source.read(4):
        size = int.from_bytes(header, "little")
        if len(header) != 4 or not 0 < size <= 2800:
            return
        data = source.read(size)
        if len(data) != size:
            return
        pcm = render(voice, data.decode("utf-8"))
        sink.write(len(pcm).to_bytes(4, "little"))
        sink.write(pcm)
        sink.flush()
        del data, pcm


if __name__ == "__main__":
    main()
