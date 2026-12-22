"""Local Whisper recognition and Piper playback with Windows desktop fallback."""
from contextlib import contextmanager
import io
import os
import re
import subprocess
import wave
from pathlib import Path
from threading import Lock

from fastapi import HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

SAMPLE_RATE = 16000
MAX_BYTES = SAMPLE_RATE * 2 * 12
_lock = Lock()

# No user input in the command line. Neither operation opens the default audio device.
_SETUP = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$stream = [IO.MemoryStream]::new()
$output = [Console]::OpenStandardOutput()
"""
_SPEAK = _SETUP + r"""
$text = [IO.StreamReader]::new([Console]::OpenStandardInput(),[Text.Encoding]::UTF8).ReadToEnd()
$voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,16,1)
$voice.SetOutputToAudioStream($stream,$format)
$voice.Speak($text)
$voice.SetOutputToNull()
$voice.Dispose()
$stream.WriteTo($output)
"""
_LISTEN = _SETUP + r"""
[Console]::OpenStandardInput().CopyTo($stream)
$stream.Position = 0
$culture = [Globalization.CultureInfo]::GetCultureInfo('en-US')
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($culture)
$phrases = [System.Speech.Recognition.Choices]::new([string[]]@(
 'what should I do next','what should I do before gaming tonight','what is due today',
 'what is at risk','what needs review','which tasks are overdue','what have I snoozed',
 'what did my emails say','why that one','what about the second one','what about the third one',
 'how does feedback affect my list','why are my alerts held','I have thirty minutes'))
$builder = [System.Speech.Recognition.GrammarBuilder]::new()
$builder.Culture = $culture
$builder.Append($phrases)
$engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($builder))
$engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,16,1)
$engine.SetInputToAudioStream($stream,$format)
$result = $engine.Recognize([TimeSpan]::FromSeconds(12))
if ($result -and $result.Confidence -ge 0.35) {
  $bytes = [Text.Encoding]::UTF8.GetBytes($result.Text)
  $output.Write($bytes,0,$bytes.Length)
}
$engine.Dispose()
"""


@contextmanager
def speech_slot():
    if not _lock.acquire(blocking=False):
        raise HTTPException(429, "Voice is busy. Try again shortly.")
    try:
        yield
    finally:
        _lock.release()


def piper_audio(data):
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    folder = Path(os.environ["LOCALAPPDATA"]) / "Vigil" / "VoiceComparison"
    exe = folder / "venv/Scripts/python.exe"
    model = folder / "en_US-lessac-medium.onnx"
    try:
        if not all(path.is_file() for path in (exe, model, model.with_suffix(".onnx.json"))):
            return None
        worker = Path(__file__).with_name("piper_reply.py")
        result = subprocess.run([str(exe), "-I", str(worker), str(model)],
                                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=12, check=True)
        pcm = result.stdout
        if len(pcm) >= 2 and len(pcm) % 2 == 0 and any(pcm):
            return pcm
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def run(script, data):
    if os.name != "nt":
        raise HTTPException(503, "Local voice requires Windows desktop speech.")
    try:
        exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
                                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=20, check=True)
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "Check Windows English speech support or use text chat.") from None


def whisper_text(data):
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    folder = Path(os.environ["LOCALAPPDATA"]) / "Vigil" / "WhisperTrial"
    exe = folder / "cpu/Release/whisper-cli.exe"
    model = folder / "base.bin"
    try:
        if not exe.is_file() or not model.is_file():
            return None
        stream = io.BytesIO()
        with wave.open(stream, "wb") as output:
            output.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
            # Short pauses keep speech away from the edges of the clip.
            output.writeframes(bytes(4800) + data + bytes(9600))
        # v1.9.2 treats '-' as the output basename too. Override it to
        # keep console text enabled. No file output format is requested.
        result = subprocess.run(
            [str(exe), "-m", str(model), "-ng", "-nt", "-of", "unused", "-f", "-"],
            cwd=exe.parent, input=stream.getvalue(), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=12, check=True)
        text = " ".join(result.stdout.decode("utf-8").split())
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None
    if len(text) > 500 or not any(c.isalnum() for c in text):
        return None
    if re.fullmatch(r"(?:\[[^\]]*\]|\([^)]*\)|♪[^♪]*♪)[.?!]*", text):
        return None
    return text


def recognize(data):
    if not 6400 <= len(data) <= MAX_BYTES or len(data) % 2:
        raise HTTPException(400, "Hold to talk for at least a moment.")
    if not any(data):
        raise HTTPException(422, "No audio detected. Check the microphone or type your question.")
    with speech_slot():
        text = whisper_text(data)
        engine = "whisper"
        if not text:
            engine = "windows"
            text = run(_LISTEN, data).decode("utf-8", errors="replace").strip()
    if not text or len(text) > 500:
        raise HTTPException(422, "Speech was unclear. Try again or type your question.")
    return {"transcript": text.replace("thirty minutes", "30 minutes"), "recognizer": engine}


def synthesize(data):
    try:
        text = data.decode("utf-8").strip()
    except UnicodeDecodeError:
        text = ""
    if not text or len(text) > 700:
        raise HTTPException(400, "Choose a shorter reply.")
    payload = text.encode("utf-8")
    with speech_slot():
        audio = piper_audio(payload)
        if audio:
            engine, rate = "piper", 22050
        else:
            engine, rate = "windows", SAMPLE_RATE
            audio = run(_SPEAK, payload)
    if not audio or len(audio) % 2:
        raise HTTPException(503, "Local speech synthesis failed.")
    stream = io.BytesIO()
    with wave.open(stream, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", ""))
        output.writeframes(audio)
    return Response(stream.getvalue(), media_type="audio/wav", headers={"X-Vigil-Voice": engine})


async def process(request: Request, operation: str):
    listen = operation == "listen"
    if not listen and operation != "speak":
        raise HTTPException(404)
    expected = "application/octet-stream" if listen else "text/plain"
    if request.headers.get("content-type", "").split(";")[0] != expected:
        raise HTTPException(415)
    limit = MAX_BYTES if listen else 2800
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "Voice input is too long.")
        data.extend(chunk)
    return await run_in_threadpool(recognize if listen else synthesize, bytes(data))
