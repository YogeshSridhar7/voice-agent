"""Generate a repeatable macOS synthetic speech fixture; no API key required."""
from pathlib import Path
import subprocess
import tempfile
import wave
from array import array

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "audio" / "capital_of_france.wav"
QUESTION = "What is the capital of France?"

def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        aiff = Path(folder) / "question.aiff"
        wav = Path(folder) / "question.wav"
        subprocess.run(["say", "-o", str(aiff), QUESTION], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000",
                        "-c", "1", str(aiff), str(wav)], check=True)
        with wave.open(str(wav), "rb") as src:
            assert src.getnchannels() == 1 and src.getsampwidth() == 2
            rate = src.getframerate()
            samples = array("h", src.readframes(src.getnframes()))
        # Trim long leading/trailing silence. Keep 50 ms safety margins.
        # The benchmark measures from the fixture end, not a perfect VAD boundary.
        threshold = max(80, int(max(abs(x) for x in samples) * .012))
        active = [i for i, x in enumerate(samples) if abs(x) >= threshold]
        if not active:
            raise RuntimeError("Generated fixture has no speech energy")
        pad = int(rate * .05)
        trimmed = samples[max(0, active[0]-pad):min(len(samples), active[-1]+pad+1)]
        with wave.open(str(OUT), "wb") as dest:
            dest.setnchannels(1)
            dest.setsampwidth(2)
            dest.setframerate(rate)
            dest.writeframes(trimmed.tobytes())
    print(f"Created {OUT} ({len(trimmed)/rate:.2f}s): {QUESTION}")

if __name__ == "__main__":
    main()
