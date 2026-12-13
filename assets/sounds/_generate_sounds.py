#!/usr/bin/env python3
"""
Generate CC0 1.0 (public domain) sound effects for Chess_analyzer.

Every event has its own physical gesture (tap, collision, crossing slides,
fall, sparkle...). Each theme plays that gesture with its own material:
  classic_wood - wooden knocks and wood-on-board scraping
  stone        - hard dry clacks on slate, gritty stone-on-stone scrapes
  soft         - felt pats, warm hums and cloth brushing
"""
import os
import wave

import numpy as np

SAMPLE_RATE = 44100
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
MIN_SECONDS = 0.6  # macOS QSoundEffect can stay silent on shorter files



def _bandpass(x, centres, q):
    """Band-pass whose centre frequency can move over time."""
    y = np.empty_like(x)
    low = band = 0.0
    for i, (v, fc) in enumerate(zip(x, centres, strict=True)):
        f = 2 * np.sin(np.pi * fc / SAMPLE_RATE)
        low += f * band
        high = v - low - band / q
        band += f * high
        y[i] = band
    return y


def _swell(t):
    return np.sin(np.pi * t / t[-1]) ** 2


def wood_slide(f0, f1, seconds):
    """A piece dragged across the board: grainy, filtered friction."""
    t = _time(seconds)
    rng = np.random.default_rng(int(f0 + 3 * f1))
    grain = 0.6 + 0.4 * np.sin(2 * np.pi * np.cumsum(np.linspace(f0, f1, t.size) / 12) / SAMPLE_RATE)
    x = _bandpass(rng.uniform(-1, 1, t.size) * grain, np.linspace(f0, f1, t.size) * 2, 3)
    return x / np.max(np.abs(x)) * _swell(t) * 0.8


def stone_slide(f0, f1, seconds):
    """Stone dragged over slate: high, thin grit -- a dry mineral squeak."""
    t = _time(seconds)
    rng = np.random.default_rng(int(f0 + 3 * f1))
    grit = _bandpass(rng.uniform(-1, 1, t.size), np.linspace(f0, f1, t.size) * 4, 3)
    return grit / np.max(np.abs(grit)) * _swell(t) * 0.6


def soft_slide(f0, f1, seconds):
    t = _time(seconds)
    rng = np.random.default_rng(int(f0 + 3 * f1))
    cloth = _bandpass(rng.uniform(-1, 1, t.size), np.linspace(f0, f1, t.size) * 1.5, 1.5)
    cloth = _lowpass(cloth, 1800)
    return cloth / np.max(np.abs(cloth)) * _swell(t) * 0.8


# n(pitch, start, strength)           = a struck note (pitch in semitones)
# s(from, to, start, seconds, strength) = a slide between two pitches
def n(pitch, start, gain=1.0):
    return ("note", pitch, start, gain)


def r(pitch, start, gain=1.0):
    return ("ring", pitch, start, gain)


def s(p0, p1, start, seconds, gain=1.0):
    return ("slide", p0, p1, start, seconds, gain)


SCORES = {
    # one piece set down
    "move": [n(0, 0)],
    # collision, then the taken piece rattles away
    "capture": [n(7, 0), n(2, 0.012), n(-5, 0.09, 0.6), n(-3, 0.14, 0.35), n(-4, 0.175, 0.2)],
    # the only sliding sound: two pieces cross and both settle
    "castle": [s(-7, 9, 0, 0.32), s(9, -7, 0.02, 0.32), n(-3, 0.33, 0.8), n(4, 0.43, 0.8)],
    # urgent knock-knock, high
    "check": [n(12, 0), n(12, 0.10, 0.9)],
    # a short stuttering "brrp": the move is stuck
    "illegal": [n(-12, 0), n(-12, 0.035, 0.9), n(-12, 0.07, 0.8)],
    # royal fanfare: ta-ta-TAA
    "promotion": [n(0, 0, 0.6), n(0, 0.09, 0.6), r(7, 0.18), r(12, 0.18, 0.7), r(16, 0.18, 0.5)],
    # pieces being laid out: a quick scatter of light taps
    "game_load": [n(2, 0, 0.5), n(-1, 0.055, 0.6), n(4, 0.12, 0.45), n(0, 0.17, 0.7), n(-3, 0.25, 0.9)],
    # one opening gong
    "game_start": [r(-12, 0), r(-5, 0, 0.6), r(0, 0.01, 0.3)],
    # two closing chords: tension, then rest
    "game_end": [r(-5, 0, 0.6), r(2, 0, 0.5), r(-12, 0.42), r(0, 0.42, 0.6), r(4, 0.42, 0.5)],
    # ticking that speeds up, then "done"
    "analysis_complete": [n(5, 0, 0.3), n(5, 0.12, 0.35), n(5, 0.21, 0.4), n(5, 0.27, 0.45), r(17, 0.38)],
    # "uh-oh": two plain notes, the second lower
    "mistake": [n(3, 0, 0.9), n(-2, 0.18)],
    # heavy "dun... dun... DUNN", low and sour
    "blunder": [n(-4, 0, 0.7), n(-7, 0.20, 0.8), r(-13, 0.42), r(-12, 0.42, 0.6)],
    # twinkle: two high notes trembling and growing
    "brilliant": [n(19 if i % 2 == 0 else 24, i * 0.05, 0.25 + i * 0.09) for i in range(8)],
}

# Peak level per event in dBFS. Frequent cues are the quietest.
LEVELS = {"move": -15, "capture": -13, "castle": -14, "illegal": -15, "brilliant": -15}
DEFAULT_LEVEL = -13

def _time(seconds):
    return np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE


def _attack(t, seconds):
    """Raised-cosine fade-in (no clicks)."""
    return 0.5 - 0.5 * np.cos(np.pi * np.minimum(t / seconds, 1.0))


def _lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SAMPLE_RATE)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def _knock(freq, seconds, decay, tap_level):
    t = _time(seconds)
    body = (np.sin(2 * np.pi * freq * t) * np.exp(-t / decay)
            + 0.25 * np.sin(2 * np.pi * freq * 2.57 * t) * np.exp(-t / (decay * 0.3)))
    noise = np.random.default_rng(int(freq * 10)).uniform(-1, 1, t.size)
    tap = _lowpass(noise, 1600) * np.exp(-t / 0.004)
    return (body + tap_level * tap) * _attack(t, 0.0015)


def _clack(freq, seconds, decay, crack_level):
    """A stone strike: a high mineral ping with a glassy crack transient.

    This is deliberately NOT a knock with new numbers. Wood and stone differ
    in physics, so they differ in topology: stone rings high with two close
    beating partials (a near-octave at 1.98x and a fifth above that), and
    its transient is a bright ~1 ms crack -- noise low-passed at 9 kHz, not
    the dull 1.6 kHz thud of wood. Where wood thuds, stone pings.
    """
    t = _time(seconds)
    ring = (np.sin(2 * np.pi * freq * t) * np.exp(-t / decay)
            + 0.45 * np.sin(2 * np.pi * freq * 1.98 * t) * np.exp(-t / (decay * 0.5))
            + 0.30 * np.sin(2 * np.pi * freq * 3.02 * t) * np.exp(-t / (decay * 0.25)))
    noise = np.random.default_rng(int(freq * 10)).uniform(-1, 1, t.size)
    crack = _lowpass(noise, 9000) * np.exp(-t / 0.0012)
    return (ring + crack_level * crack) * _attack(t, 0.0005)


# Wood: only knocks, taps and scrapes. Nothing rings like metal or glass.
def wood_voice(freq):
    return _knock(freq, 0.15, 0.028, 0.9)


def wood_ring(freq):
    return _knock(freq, 0.30, 0.060, 0.7)    # a heavier block, still dry


# Stone: slate and granite. Hard mineral strikes -- high, glassy, with a
# bright crack. Where wood thuds, stone pings.
def stone_voice(freq):
    return _clack(freq, 0.16, 0.030, 0.8)


def stone_ring(freq):
    """A struck pebble: beating high partials that hum longer than a clack."""
    t = _time(0.35)
    hum = (np.sin(2 * np.pi * freq * t) + 0.6 * np.sin(2 * np.pi * freq * 1.006 * t)
           + 0.3 * np.sin(2 * np.pi * freq * 2.01 * t) * np.exp(-t / 0.08))
    noise = np.random.default_rng(int(freq * 10)).uniform(-1, 1, t.size)
    crack = _lowpass(noise, 9000) * np.exp(-t / 0.0012)
    return (hum * np.exp(-t / 0.10) + 0.5 * crack) * _attack(t, 0.001)


# Soft: felt pads and cloth. Muffled, rounded, no sharp edges.
def soft_voice(freq):
    t = _time(0.20)
    noise = np.random.default_rng(int(freq * 10)).uniform(-1, 1, t.size)
    pat = _lowpass(_lowpass(noise, 700), 700) * np.exp(-t / 0.015)
    body = np.sin(2 * np.pi * freq * t) * np.exp(-t / 0.05)
    return (body + 1.8 * pat) * _attack(t, 0.012) * np.minimum(1.0, (t[-1] - t) / 0.03)


def soft_ring(freq):
    t = _time(0.55)
    hum = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * freq * 1.005 * t)
    return hum * np.exp(-t / 0.18) * _attack(t, 0.045) * np.minimum(1.0, (t[-1] - t) / 0.1)


# theme: (note, slide, ring instruments, root frequency in Hz)
THEMES = {
    "classic_wood": (wood_voice, wood_slide, wood_ring, 220.00),
    "stone": (stone_voice, stone_slide, stone_ring, 880.00),
    "soft": (soft_voice, soft_slide, soft_ring, 293.66),
}


def render(event, theme):
    note, slide, ring, root = THEMES[theme]

    def hz(pitch):
        return root * 2 ** (pitch / 12)

    parts = []
    struck = 0
    for item in SCORES[event]:
        if item[0] == "note":
            _, pitch, start, gain = item
            tone = note(hz(pitch))
        elif item[0] == "ring":
            _, pitch, start, gain = item
            tone = ring(hz(pitch))
            if theme == "classic_wood":  # blocks land one after another
                start += struck * 0.04
                struck += 1
        else:
            _, p0, p1, start, seconds, gain = item
            tone = slide(hz(p0), hz(p1), seconds)
        parts.append((tone * gain, int(start * SAMPLE_RATE)))
    out = np.zeros(max(at + tone.size for tone, at in parts))
    for tone, at in parts:
        out[at:at + tone.size] += tone
    target = 10 ** (LEVELS.get(event, DEFAULT_LEVEL) / 20)
    return out / np.max(np.abs(out)) * target


def write_wav(path, signal):
    pad = max(0, int(MIN_SECONDS * SAMPLE_RATE) - signal.size)
    pcm = (np.pad(signal, (0, pad)) * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())


def main():
    for theme in THEMES:
        theme_dir = os.path.join(OUT_DIR, theme)
        os.makedirs(theme_dir, exist_ok=True)
        for event in SCORES:
            write_wav(os.path.join(theme_dir, event + ".wav"), render(event, theme))
        print(f"{theme}: {len(SCORES)} sounds written")


if __name__ == "__main__":
    main()
