# build_short_v3.py
# Full pipeline + TikTok-style captions (3 words per subtitle cue) + captions match bottom-left title styling
#
# Assumptions:
# - Episode folders: C:\Users\marta\Desktop\Beauty AI Chanel\episode\New Episodes\<episode_name>\
# - Each episode contains:
#     video1.mp4, video2.mp4, video3.mp4
#     a.(jpg|png|webp), b.(jpg|png|webp), c.(jpg|png|webp), d.(jpg|png|webp)
#     voiceover.(m4a|mp3|wav)
#     meta.txt with:
#         Product Name: ...
#         Category: ...
# - Music bed (long): C:\Users\marta\Desktop\Beauty AI Chanel\08_Music\bed.mp3
# - Captions are generated from the voiceover (English), then rewritten into many short cues:
#     * ALL CAPS
#     * 3 words per caption cue (so only 2–3 words on screen at once)
# - Captions match the bottom-left overlay style: white text, purple border, subtle shadow
#
# Output:
# - C:\Users\marta\Desktop\Beauty AI Chanel\episode\Completed Episodes\<episode_name>\<episode_name>.mp4
#
# Run (PowerShell):
#   cd "C:\Users\marta\Desktop\Beauty AI Chanel\01_Scripts"
#   python .\build_short_v3.py

import re
import sys
import shutil
import json
import subprocess
from pathlib import Path
from datetime import datetime

# ------------------ PATHS ------------------
BASE_DIR = Path(r"C:\Users\marta\Desktop\Beauty AI Chanel")
NEW_DIR  = BASE_DIR / "episode" / "New Episodes"
OUT_DIR  = BASE_DIR / "episode" / "Completed Episodes"
FONT_DIR = BASE_DIR / "09_Font"
MUSIC_BED = BASE_DIR / "08_Music" / "goodtimes.mp3"   # <-- set your bed filename

# ------------------ VIDEO SETTINGS ------------------
FPS = 30
W, H = 1080, 1920
INTRO_SEC = 6
SCALE_MAX = 1.20
WEIGHTS = {"a": 4, "b": 4, "c": 4, "d": 4}

# ------------------ OVERLAY STYLE (bottom-left title) ------------------
TITLE_FONT_SIZE = 44
TITLE_BORDER_W = 6
TITLE_BORDER_COLOR = "0x7A3FF2"  # purple
TITLE_FONT_COLOR = "0xF4F4F4"
TITLE_SHADOW_COLOR = "0x000000@0.6"
TITLE_SHADOW_X = 2
TITLE_SHADOW_Y = 2

# Category tag (top-right)
CAT_FONT_SIZE = 40
CAT_FONT_COLOR = "0xFFFFFF"
CAT_SHADOW_COLOR = "0x000000@0.6"
CAT_SHADOW_X = 2
CAT_SHADOW_Y = 2

# ------------------ CAPTIONS STYLE (match title vibe) ------------------
CAP_WORDS_PER_CUE = 3
CAP_MIN_CUE_DUR = 0.35

# Use same strong styling as title
CAP_FONT_SIZE = 44
CAP_OUTLINE = 6
CAP_SHADOW = 2

# ASS color format = &HAABBGGRR (Alpha, Blue, Green, Red)
# Purple #7A3FF2 → BGR = F2 3F 7A
CAP_OUTLINE_COLOR_ASS = "&H00F23F7A"
CAP_PRIMARY_COLOR_ASS = "&H00FFFFFF"
CAP_SHADOW_COLOR_ASS  = "&H60000000"

# 1080x1920 vertical video
# 15% from top = 1920 * 0.15 = 288 pixels
CAP_ALIGNMENT = 8      # top-center
CAP_MARGIN_V = 288


# ------------------ BURN OVERLAYS + CAPTIONS (video-only) ------------------
def ffpath(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:")

def burn(base_video: Path, font: Path, product: str, category: str, srt: Path, out: Path, log_path: Path):
    pn = product.upper().replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    cat = category.upper().replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")

    font_q = f"'{ffpath(font)}'"
    srt_q = f"'{ffpath(srt)}'"
    fontsdir_q = f"'{ffpath(FONT_DIR)}'"

    # ASS subtitle style override (THIS controls caption positioning)
    force_style = (
        f"FontName=Inter,FontSize={CAP_FONT_SIZE},Bold=1,"
        f"PrimaryColour={CAP_PRIMARY_COLOR_ASS},"
        f"OutlineColour={CAP_OUTLINE_COLOR_ASS},"
        f"BorderStyle=1,Outline={CAP_OUTLINE},"
        f"Shadow={CAP_SHADOW},"
        f"Alignment={CAP_ALIGNMENT},"
        f"MarginL=0,MarginR=0,MarginV={CAP_MARGIN_V}"
    )

    vf = (
        f"[0:v]"
        f"drawtext=fontfile={font_q}:text='{pn}':fontsize={TITLE_FONT_SIZE}:"
        f"fontcolor={TITLE_FONT_COLOR}:"
        f"x=55:y=h-70-text_h:"
        f"borderw={TITLE_BORDER_W}:bordercolor={TITLE_BORDER_COLOR}:"
        f"shadowx={TITLE_SHADOW_X}:shadowy={TITLE_SHADOW_Y}:shadowcolor={TITLE_SHADOW_COLOR}"
    )

    if category.strip():
        vf += (
            f",drawtext=fontfile={font_q}:text='{cat}':fontsize={CAT_FONT_SIZE}:"
            f"fontcolor={CAT_FONT_COLOR}:"
            f"x=w-55-text_w:y=55:"
            f"shadowx={CAT_SHADOW_X}:shadowy={CAT_SHADOW_Y}:shadowcolor={CAT_SHADOW_COLOR}"
        )

    # Apply subtitles with forced styling
    vf += (
        f",subtitles={srt_q}:fontsdir={fontsdir_q}:charenc=UTF-8:"
        f"force_style='{force_style}'[vout]"
    )

    run([
        "ffmpeg", "-y", "-nostdin",
        "-i", str(base_video),
        "-filter_complex", vf,
        "-map", "[vout]",
        "-an",
        "-r", str(FPS),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", "veryfast",
        str(out)
    ], timeout=FINAL_TIMEOUT, log_path=log_path)

# ------------------ AUDIO TARGETS ------------------
VOICE_LUFS = -16
VOICE_TP   = -1.5
VOICE_LRA  = 11

# Music baseline volume ~ 1/10 of voice + ducking
MUSIC_VOL = 0.18
DUCK_THRESHOLD = 0.03
DUCK_RATIO = 12
DUCK_ATTACK = 10
DUCK_RELEASE = 200

SEGMENT_TIMEOUT = 240
FINAL_TIMEOUT   = 900

# ---------- logging ----------
def log_line(log_path: Path, line: str):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

def run(cmd, timeout=None, log_path: Path | None = None):
    stamp = datetime.now().strftime("%H:%M:%S")
    banner = f"\n========== {stamp} RUN ==========\n" + " ".join(cmd) + "\n"
    print(banner)
    if log_path:
        log_line(log_path, banner.strip())
    subprocess.run(cmd, check=True, timeout=timeout)

def require(p: Path, label: str):
    if not p.exists():
        raise FileNotFoundError(f"Missing {label}: {p}")

def find_first(paths):
    for p in paths:
        if p.exists():
            return p
    return None

def find_with_any_ext(stem: Path, exts):
    for e in exts:
        p = stem.with_suffix(e)
        if p.exists():
            return p
    return None

def pick_font():
    font = FONT_DIR / "Inter-Black.ttf"
    require(font, "font Inter-Black.ttf (put it in 09_Font)")
    return font

def ffprobe_duration(p: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(p)
    ], text=True).strip()
    return float(out)

def parse_meta(meta: Path):
    txt = meta.read_text(encoding="utf-8", errors="ignore")

    def get(key):
        m = re.search(rf"^{re.escape(key)}\s*:\s*(.+)$", txt, re.I | re.M)
        return m.group(1).strip() if m else ""

    return get("Product Name"), get("Category")

def normalize_to_wav(in_audio: Path, out_wav: Path, log_path: Path):
    run([
        "ffmpeg", "-y", "-nostdin",
        "-i", str(in_audio),
        "-vn",
        "-ac", "1",
        "-ar", "48000",
        "-c:a", "pcm_s16le",
        str(out_wav)
    ], timeout=SEGMENT_TIMEOUT, log_path=log_path)

# ------------------ CAPTIONS (SRT rewrite into 3-word cues) ------------------
SRT_BLOCK_RE = re.compile(
    r"(?ms)^\s*(\d+)\s*\n"
    r"(\d\d:\d\d:\d\d,\d\d\d)\s*-->\s*(\d\d:\d\d:\d\d,\d\d\d)\s*\n"
    r"(.*?)(?=\n\s*\n|\Z)"
)

def clean_caption_text(text: str) -> str:
    t = text.replace("\r", " ").replace("\n", " ")
    t = re.sub(r"\s+", " ", t).strip()
    t = t.replace("’", "'")
    return t

def srt_time_to_seconds(t: str) -> float:
    hh, mm, rest = t.split(":")
    ss, ms = rest.split(",")
    return int(hh)*3600 + int(mm)*60 + int(ss) + int(ms)/1000.0

def seconds_to_srt_time(x: float) -> str:
    if x < 0: x = 0
    hh = int(x // 3600)
    x -= hh*3600
    mm = int(x // 60)
    x -= mm*60
    ss = int(x)
    ms = int(round((x - ss) * 1000))
    if ms == 1000:
        ss += 1
        ms = 0
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"

def rewrite_srt_into_3word_cues(in_srt: Path, out_srt: Path, words_per_cue: int, min_cue_dur: float):
    src = in_srt.read_text(encoding="utf-8", errors="ignore")
    out_blocks = []
    idx = 1

    for m in SRT_BLOCK_RE.finditer(src):
        start_s = srt_time_to_seconds(m.group(2))
        end_s   = srt_time_to_seconds(m.group(3))
        body = clean_caption_text(m.group(4)).upper()
        if not body:
            continue

        words = body.split(" ")
        chunks = [" ".join(words[i:i+words_per_cue]) for i in range(0, len(words), words_per_cue)]
        n = len(chunks)
        if n == 0:
            continue

        total = max(0.0, end_s - start_s)
        cue_dur = max(min_cue_dur, total / n) if total > 0 else min_cue_dur

        for j, text in enumerate(chunks):
            s = start_s + j * cue_dur
            e = min(end_s, s + cue_dur)
            if e <= s:
                break
            out_blocks.append(
                f"{idx}\n{seconds_to_srt_time(s)} --> {seconds_to_srt_time(e)}\n{text}\n"
            )
            idx += 1

    out_srt.write_text("\n".join(out_blocks).strip() + "\n", encoding="utf-8")

def whisper_srt(ep_dir: Path, voice_wav: Path, log_path: Path) -> Path:
    base_srt = ep_dir / "voice.srt"
    out_srt  = ep_dir / "captions.srt"
    if base_srt.exists(): base_srt.unlink()
    if out_srt.exists(): out_srt.unlink()

    run([sys.executable, "-m", "whisper", str(voice_wav),
         "--task", "transcribe",
         "--language", "en",
         "--output_format", "srt",
         "--output_dir", str(ep_dir)], timeout=FINAL_TIMEOUT, log_path=log_path)

    require(base_srt, "whisper output voice.srt")
    rewrite_srt_into_3word_cues(base_srt, out_srt, CAP_WORDS_PER_CUE, CAP_MIN_CUE_DUR)
    return out_srt

# ------------------ VIDEO SEGMENTS (silent) ------------------
def make_intro(src: Path, out: Path, log_path: Path):
    run([
        "ffmpeg", "-y", "-nostdin",
        "-ss", "0", "-t", str(INTRO_SEC),
        "-i", str(src),
        "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1",
        "-r", str(FPS),
        "-an",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-preset", "veryfast",
        str(out)
    ], timeout=SEGMENT_TIMEOUT, log_path=log_path)

def make_img(img: Path, out: Path, dur: float, log_path: Path):
    sw, sh = int(W * SCALE_MAX), int(H * SCALE_MAX)
    x = f"({sw}-{W})*t/{max(dur, 0.001)}"
    y = f"({sh}-{H})*t/{max(dur, 0.001)}*0.4"
    run([
        "ffmpeg", "-y", "-nostdin",
        "-loop", "1", "-t", f"{dur:.3f}",
        "-i", str(img),
        "-vf",
        f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H}:x='{x}':y='{y}',setsar=1,format=yuv420p",
        "-r", str(FPS),
        "-an",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-preset", "veryfast",
        str(out)
    ], timeout=SEGMENT_TIMEOUT, log_path=log_path)

def concat(clips, out: Path, work: Path, log_path: Path):
    lst = work / "concat_list.txt"
    lst.write_text("".join([f"file '{c.as_posix()}'\n" for c in clips]), encoding="utf-8")
    run(["ffmpeg", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)],
        timeout=SEGMENT_TIMEOUT, log_path=log_path)

# ------------------ BURN OVERLAYS + CAPTIONS (video-only) ------------------
def ffpath(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:")

def burn(base_video: Path, font: Path, product: str, category: str, srt: Path, out: Path, log_path: Path):
    # escape text for drawtext
    pn = product.upper().replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    cat = category.upper().replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")

    font_q = f"'{ffpath(font)}'"
    srt_q  = f"'{ffpath(srt)}'"
    fontsdir_q = f"'{ffpath(FONT_DIR)}'"

    # ---- ASS subtitles style (this affects ONLY the subtitles filter) ----
    force_style = (
    f"FontName=Inter,FontSize={CAP_FONT_SIZE},Bold=1,"
    f"PrimaryColour={CAP_PRIMARY_COLOR_ASS},"
    f"OutlineColour={CAP_OUTLINE_COLOR_ASS},BorderStyle=1,Outline={CAP_OUTLINE},"
    f"Shadow={CAP_SHADOW},"
    f"Alignment=8,"
    f"MarginL=0,MarginR=0,MarginV=288"
)

    # ---- Video filtergraph: title + optional category + subtitles ----
    vf = (
        f"[0:v]"
        f"drawtext=fontfile={font_q}:text='{pn}':fontsize={TITLE_FONT_SIZE}:"
        f"fontcolor={TITLE_FONT_COLOR}:"
        f"x=55:y=h-70-text_h:"
        f"borderw={TITLE_BORDER_W}:bordercolor={TITLE_BORDER_COLOR}:"
        f"shadowx={TITLE_SHADOW_X}:shadowy={TITLE_SHADOW_Y}:shadowcolor={TITLE_SHADOW_COLOR}"
    )

    if category.strip():
        vf += (
            f",drawtext=fontfile={font_q}:text='{cat}':fontsize={CAT_FONT_SIZE}:"
            f"fontcolor={CAT_FONT_COLOR}:"
            f"x=w-55-text_w:y=55:"
            f"shadowx={CAT_SHADOW_X}:shadowy={CAT_SHADOW_Y}:shadowcolor={CAT_SHADOW_COLOR}"
        )

    vf += f",subtitles={srt_q}:fontsdir={fontsdir_q}:force_style='{force_style}'[vout]"

    # If you build an ffmpeg cmd elsewhere, return vf; otherwise use it here.
    return vf
# ------------------ AUDIO: normalize voice + 1/10 music + duck ------------------
VOICE_LUFS = -14   # Shorts-friendly; was -16 (too quiet for many)
VOICE_TP   = -1.5
VOICE_LRA  = 11

MUSIC_VOL = 0.06   # 0.10 is often too loud; start at 0.06
DUCK_THRESHOLD = 0.02
DUCK_RATIO = 12
DUCK_ATTACK = 5
DUCK_RELEASE = 250

def loudnorm_two_pass_to_wav(in_wav: Path, out_wav: Path, log_path: Path):
    """
    Two-pass loudnorm. Produces a normalized WAV (pcm_s16le) suitable for consistent mixes.
    """
    # Pass 1: analysis (JSON)
    cmd1 = [
        "ffmpeg", "-y", "-nostdin",
        "-i", str(in_wav),
        "-af", f"loudnorm=I={VOICE_LUFS}:TP={VOICE_TP}:LRA={VOICE_LRA}:print_format=json",
        "-f", "null", "NUL"
    ]
    # Capture stderr (ffmpeg prints loudnorm JSON there)
    stamp = datetime.now().strftime("%H:%M:%S")
    banner = f"\n========== {stamp} RUN (LOUDNORM PASS1) ==========\n" + " ".join(cmd1) + "\n"
    print(banner)
    if log_path:
        log_line(log_path, banner.strip())

    p = subprocess.run(cmd1, text=True, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"loudnorm pass1 failed:\n{p.stderr}")

    # Extract JSON from stderr
    m = re.search(r"\{[\s\S]*\}", p.stderr)
    if not m:
        raise RuntimeError("Could not find loudnorm JSON in ffmpeg output.")
    stats = json.loads(m.group(0))

    measured_I     = stats["input_i"]
    measured_TP    = stats["input_tp"]
    measured_LRA   = stats["input_lra"]
    measured_thresh= stats["input_thresh"]
    offset         = stats["target_offset"]

    # Pass 2: apply using measured values
    cmd2 = [
        "ffmpeg", "-y", "-nostdin",
        "-i", str(in_wav),
        "-af",
        "loudnorm="
        f"I={VOICE_LUFS}:TP={VOICE_TP}:LRA={VOICE_LRA}:"
        f"measured_I={measured_I}:measured_TP={measured_TP}:"
        f"measured_LRA={measured_LRA}:measured_thresh={measured_thresh}:"
        f"offset={offset}:linear=true:print_format=summary",
        "-ac", "1", "-ar", "48000",
        "-c:a", "pcm_s16le",
        str(out_wav)
    ]
    run(cmd2, timeout=FINAL_TIMEOUT, log_path=log_path)

def mix_voice_and_music_ducked_normalized(voice_wav: Path, music_wav: Path, out_audio: Path, log_path: Path):
    """
    - Two-pass loudnorm on voice to consistent LUFS
    - Music trimmed to voice length, kept low
    - Duck music under voice
    - Limit final mix to avoid peak-driven gain weirdness
    """
    voice_dur = ffprobe_duration(voice_wav)

    # 1) Normalize voice to a new wav
    norm_voice = voice_wav.parent / "voice_norm.wav"
    loudnorm_two_pass_to_wav(voice_wav, norm_voice, log_path)

    # 2) Mix with ducking + limiter
    run([
        "ffmpeg", "-y", "-nostdin",
        "-i", str(norm_voice),
        "-t", f"{voice_dur:.3f}", "-i", str(music_wav),
        "-filter_complex",
        f"[0:a]atrim=0:{voice_dur:.3f},asetpts=PTS-STARTPTS[vox];"
        f"[1:a]atrim=0:{voice_dur:.3f},asetpts=PTS-STARTPTS,volume={MUSIC_VOL}[mus0];"
        f"[mus0][vox]sidechaincompress=threshold={DUCK_THRESHOLD}:ratio={DUCK_RATIO}:"
        f"attack={DUCK_ATTACK}:release={DUCK_RELEASE}[mus];"
        f"[mus][vox]amix=inputs=2:normalize=0,"
        f"alimiter=limit=0.95[aout]",
        "-map", "[aout]",
        "-c:a", "aac", "-b:a", "192k",
        str(out_audio)
    ], timeout=FINAL_TIMEOUT, log_path=log_path)

# ------------------ MUX VIDEO + AUDIO ------------------
def mux(video: Path, audio: Path, out: Path, log_path: Path):
    tmp = out.with_suffix(".tmp.mp4")
    if tmp.exists():
        tmp.unlink(missing_ok=True)

    run([
        "ffmpeg", "-y", "-nostdin",
        "-i", str(video),
        "-i", str(audio),
        "-c:v", "copy",
        "-c:a", "aac",
        "-shortest",
        str(tmp)
    ], timeout=FINAL_TIMEOUT, log_path=log_path)

    if out.exists():
        out.unlink(missing_ok=True)
    tmp.replace(out)

# ------------------ EPISODE PIPELINE ------------------
def render_episode(ep: Path, font: Path):
    name = ep.name
    print(f"\n=== RENDER: {name} ===")

    v1 = ep / "video1.mp4"; v2 = ep / "video2.mp4"; v3 = ep / "video3.mp4"
    meta = ep / "meta.txt"
    voice_in = find_first([ep / "voiceover.m4a", ep / "voiceover.mp3", ep / "voiceover.wav"])
    a = find_with_any_ext(ep / "a", [".jpg", ".png", ".webp"])
    b = find_with_any_ext(ep / "b", [".jpg", ".png", ".webp"])
    c = find_with_any_ext(ep / "c", [".jpg", ".png", ".webp"])
    d = find_with_any_ext(ep / "d", [".jpg", ".png", ".webp"])

    require(v1, "video1.mp4"); require(v2, "video2.mp4"); require(v3, "video3.mp4")
    require(meta, "meta.txt"); require(MUSIC_BED, "music bed file")
    if not voice_in:
        raise FileNotFoundError(f"Missing voiceover.(m4a|mp3|wav) in {ep}")
    if not all([a, b, c, d]):
        raise FileNotFoundError("Missing images a/b/c/d (jpg/png/webp)")

    product, category = parse_meta(meta)
    if not product:
        product = name

    out_dir = OUT_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "_work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    log_path = work / "commands.log"
    log_line(log_path, f"=== {name} ===")

    # normalize audio
    voice_wav = work / "voice.wav"
    music_wav = work / "music.wav"
    normalize_to_wav(voice_in, voice_wav, log_path)
    normalize_to_wav(MUSIC_BED, music_wav, log_path)

    # captions (3 words per cue)
    captions = whisper_srt(ep, voice_wav, log_path)

    # durations from voice length
    dur = ffprobe_duration(voice_wav)
    wsum = sum(WEIGHTS.values())
    da = dur * WEIGHTS["a"] / wsum
    db = dur * WEIGHTS["b"] / wsum
    dc = dur * WEIGHTS["c"] / wsum
    dd = dur * WEIGHTS["d"] / wsum

    # segments
    intro1 = work / "intro1.mp4"
    intro2 = work / "intro2.mp4"
    intro3 = work / "intro3.mp4"
    imgA = work / "imgA.mp4"
    imgB = work / "imgB.mp4"
    imgC = work / "imgC.mp4"
    imgD = work / "imgD.mp4"

    make_intro(v1, intro1, log_path)
    make_intro(v2, intro2, log_path)
    make_intro(v3, intro3, log_path)

    make_img(a, imgA, da, log_path)
    make_img(b, imgB, db, log_path)
    make_img(c, imgC, dc, log_path)
    make_img(d, imgD, dd, log_path)

    base = work / "base_concat.mp4"
    concat([intro1, intro2, intro3, imgA, imgB, imgC, imgD], base, work, log_path)

    # burn overlays + captions
    video = work / "video_captions.mp4"
    burn(base, font, product, category, captions, video, log_path)

    # audio mix
    audio = work / "mixed_audio.m4a"
    mix_voice_and_music_ducked_normalized(voice_wav, music_wav, audio, log_path)

    # mux final
    final = out_dir / f"{name}.mp4"
    mux(video, audio, final, log_path)
    print(f"✅ {final}")
    print(f"🧾 Commands log: {log_path}")

def main():
    require(NEW_DIR, "New Episodes folder")
    require(OUT_DIR, "Completed Episodes folder")
    require(FONT_DIR, "Font folder")
    require(MUSIC_BED, "Music bed file")

    font = pick_font()

    for ep in NEW_DIR.iterdir():
        if ep.is_dir():
            try:
                render_episode(ep, font)
            except Exception as e:
                print(f"❌ Failed: {ep.name}\n   {type(e).__name__}: {e}")

if __name__ == "__main__":
    main()