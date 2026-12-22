"""Run with the optional Piper environment. Only validated PCM goes to stdout."""
import io
import sys
import wave


def main():
    import numpy as np
    from piper_tts import PiperVoice, SynthesisConfig

    text = sys.stdin.buffer.read().decode("utf-8")
    voice = PiperVoice.load(sys.argv[1])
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
    sys.stdout.buffer.write(np.round(samples * gain).astype("<i2").tobytes())


if __name__ == "__main__":
    main()
