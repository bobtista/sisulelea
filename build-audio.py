#!/usr/bin/env python3
"""Generate Georgian audio clips with edge-tts and embed them into index.html.

Usage: uv run --with edge-tts python3 build-audio.py
Clips are cached in audio/ (keyed by content hash); delete the folder to force
regeneration. The base64 data lands between the AUDIO-DATA markers in index.html.
"""

import asyncio
import base64
import hashlib
import json
import re
from pathlib import Path

import edge_tts

EKA = "ka-GE-EkaNeural"        # female — learner phrases, letters, words
GIORGI = "ka-GE-GiorgiNeural"  # male — the dialogue host
RATE = "-10%"

HERE = Path(__file__).parent
AUDIO_DIR = HERE / "audio"
INDEX = HERE / "index.html"

LETTER_NAMES = {
    "a": "ანი", "b": "ბანი", "g": "განი", "d": "დონი", "e": "ენი", "v": "ვინი",
    "z": "ზენი", "t": "თანი", "i": "ინი", "kk": "კანი", "l": "ლასი", "m": "მანი",
    "n": "ნარი", "o": "ონი", "pp": "პარი", "zh": "ჟანი", "r": "რაე", "s": "სანი",
    "tt": "ტარი", "u": "უნი", "p": "ფარი", "k": "ქანი", "gh": "ღანი", "q": "ყარი",
    "sh": "შინი", "ch": "ჩინი", "ts": "ცანი", "dz": "ძილი", "tss": "წილი",
    "chh": "ჭარი", "kh": "ხანი", "j": "ჯანი", "h": "ჰაე",
}

LETTER_WORDS = {
    "a": "არა", "b": "ბებია", "g": "გამარჯობა", "d": "დიდი", "e": "ერთი",
    "v": "ვარ", "z": "ზღვა", "t": "თბილისი", "i": "კი", "kk": "კი",
    "l": "ლარი", "m": "მადლობა", "n": "ნახვამდის", "o": "ორი", "pp": "პური",
    "zh": "ჟირაფი", "r": "რა", "s": "სამი", "tt": "ტაქსი", "u": "უკაცრავად",
    "p": "ფული", "k": "ქართული", "gh": "ღვინო", "q": "ყავა", "sh": "შენ",
    "ch": "ჩაი", "ts": "ცოტა", "dz": "ძალიან", "tss": "წყალი",
    "chh": "ხაჭაპური", "kh": "ხინკალი", "j": "გამარჯობა", "h": "ჰო",
}

PHRASES = {
    "hello": "გამარჯობა",
    "bye": "ნახვამდის",
    "byec": "კარგად",
    "niceday": "კარგად გაატარე დღე",
    "yes": "კი",
    "no": "არა",
    "howareyou": "როგორ ხარ?",
    "imgood": "კარგად ვარ, მადლობა",
    "andyou": "შენ?",
    "yourname": "რა გქვია?",
    "myname": "მე მქვია ბობი",
    "nicemeet": "სასიამოვნოა გაცნობა",
    "myhouse": "ეს ჩემი სახლია",
    "thanks": "მადლობა",
    "welcome": "არაფრის",
    "excuseme": "უკაცრავად",
    "howmuch": "რა ღირს?",
    "bathroom": "სად არის ტუალეტი?",
    "dontunderstand": "ვერ გავიგე",
    "speakenglish": "ინგლისურად ლაპარაკობთ?",
    "bill": "ანგარიში, თუ შეიძლება",
    "tasty": "გემრიელია",
    "cheers": "გაუმარჯოს",
    "longlife": "ბევრი ვიცოცხლოთ!",
    "shemomechama": "შემომეჭამა",
    "rose": "ვარდი უეკლოდ ვის მოუკრიფავს?",
    "eyeswater": "თვალს წყალი დაალევინა",
    "learning": "ვსწავლობ ქართულს, მაგრამ ჯერ კარგად არ ვიცი",
    "bullshit": "სისულელეა!",
}

NUMBERS = {
    "num1": "ერთი",
    "num2": "ორი",
    "num3": "სამი",
    "num4": "ოთხი",
    "num5": "ხუთი",
    "num6": "ექვსი",
    "num7": "შვიდი",
    "num8": "რვა",
    "num9": "ცხრა",
    "num10": "ათი",
    "num20": "ოცი",
    "num100": "ასი",
}

# What you HEAR (their reply) and Giorgi's dialogue lines use the male voice.
GIORGI_LINES = {
    "P_yousogood": "არა, ძალიან კარგად ლაპარაკობ!",
    "D_0": "გამარჯობა!",
    "D_1": "ჭამე, ჭამე!",
    "D_3": "ქართულად ლაპარაკობ?",
    "D_4": "არა, ძალიან კარგად ლაპარაკობ!",
}


def build_manifest():
    manifest = {}  # key -> (voice, text)
    for lid, name in LETTER_NAMES.items():
        manifest[f"L_{lid}"] = (EKA, name)
    for lid, word in LETTER_WORDS.items():
        manifest[f"W_{lid}"] = (EKA, word)
    for pid, text in PHRASES.items():
        manifest[f"P_{pid}"] = (EKA, text)
    for nid, text in NUMBERS.items():
        manifest[f"N_{nid}"] = (EKA, text)
    for key, text in GIORGI_LINES.items():
        manifest[key] = (GIORGI, text)
    return manifest


def clip_hash(voice, text):
    return hashlib.sha1(f"{voice}|{RATE}|{text}".encode()).hexdigest()[:12]


async def generate(manifest):
    AUDIO_DIR.mkdir(exist_ok=True)
    todo = {}
    for key, (voice, text) in manifest.items():
        h = clip_hash(voice, text)
        path = AUDIO_DIR / f"{h}.mp3"
        if not path.exists() or path.stat().st_size < 1000:
            todo[h] = (voice, text, path)

    sem = asyncio.Semaphore(4)

    async def one(h, voice, text, path):
        async with sem:
            for attempt in range(3):
                try:
                    await edge_tts.Communicate(text, voice, rate=RATE).save(str(path))
                    if path.stat().st_size >= 1000:
                        print(f"  {h}  {voice.split('-')[2][:6]:6s}  {text[:40]}")
                        return
                except Exception as e:
                    print(f"  retry {attempt + 1} for {text[:30]}: {e}")
                await asyncio.sleep(1 + attempt)
            raise RuntimeError(f"failed to generate: {text}")

    await asyncio.gather(*(one(h, v, t, p) for h, (v, t, p) in todo.items()))
    print(f"{len(todo)} clips generated, {len(manifest) - len(todo)} cached")


def inject(manifest):
    keys = {key: clip_hash(voice, text) for key, (voice, text) in manifest.items()}
    b64 = {}
    for h in sorted(set(keys.values())):
        data = (AUDIO_DIR / f"{h}.mp3").read_bytes()
        b64[h] = "data:audio/mpeg;base64," + base64.b64encode(data).decode()

    block = (
        "/* AUDIO-DATA-START */\n"
        f"window.AUDIO_KEYS = {json.dumps(keys)};\n"
        f"window.AUDIO_B64 = {json.dumps(b64)};\n"
        "/* AUDIO-DATA-END */"
    )
    html = INDEX.read_text(encoding="utf-8")
    new_html, n = re.subn(
        r"/\* AUDIO-DATA-START \*/.*?/\* AUDIO-DATA-END \*/",
        lambda _: block,
        html,
        flags=re.S,
    )
    if n != 1:
        raise RuntimeError(f"expected 1 marker block in index.html, found {n}")
    INDEX.write_text(new_html, encoding="utf-8")
    total = sum(len(v) for v in b64.values())
    print(f"embedded {len(b64)} unique clips ({total // 1024} KB base64) for {len(keys)} keys")


def main():
    manifest = build_manifest()
    asyncio.run(generate(manifest))
    inject(manifest)


if __name__ == "__main__":
    main()
