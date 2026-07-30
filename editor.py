"""
Video editor: Viral Top-5 countdown optimized for YouTube Shorts.
Based on frame-by-frame analysis of a 171K-like reference video.

CONSISTENCY SYSTEM (locked across every clip):
- Numbering: bottom-left column, Impact bold, white with black stroke, 200px
- Caption: below number, same column, 64px white, same stroke recipe
- Transition: hard cut + 200ms whoosh SFX (sfx/transition.wav)
- Color grade: eq + colorbalance + curves (identical recipe on every clip)
- Per-clip auto-normalization runs BEFORE the locked grade, then grade is constant
"""
import json
import logging
import random
import re
import subprocess
from pathlib import Path
from typing import List, Dict

from config import (
    EDITED_DIR, SFX_DIR, FONT_PRIMARY, FONT_FALLBACK_PATH,
    TARGET_RESOLUTION, TARGET_FPS,
    REAL_AUDIO_VOL, SFX_VOL, FREEZE_DUR
)
from state import load_used_reels

log = logging.getLogger("editor")

W, H = TARGET_RESOLUTION  # 1080, 1920

# ─── Viral Short constants ──────────────────────────────────────────────────
NUM_CLIPS = 5
TARGET_TOTAL_DURATION = 25
RANK_DURATIONS = {5: 3, 4: 3, 3: 4, 2: 4, 1: 5}
# Total: 3+3+4+4+5 = 19s

# ─── Font ────────────────────────────────────────────────────────────────────
def _resolve_font_path() -> str:
    win_font = Path("C:/Windows/Fonts/impact.ttf")
    if win_font.exists():
        return str(win_font).replace("\\", "/")
    return str(FONT_FALLBACK_PATH).replace("\\", "/")

_FONT_PATH = _resolve_font_path()

# ═══════════════════════════════════════════════════════════════════════════
# SPEC: CONSISTENCY SYSTEM — all values below are LOCKED for every clip
# ═══════════════════════════════════════════════════════════════════════════

# ─── 1. NUMBERING SYSTEM ────────────────────────────────────────────────────
# Fixed anchor: bottom-left, 6% from left, 82% from top (18% from bottom)
# Number is ABOVE caption; both locked to same column — reads as a list
RANK_LABELS = {5: "#5", 4: "#4", 3: "#3", 2: "#2", 1: "#1"}
RANK_FONT_SIZE = int(H * 0.104)       # ~200px on 1920 frame (10.4% of height)
RANK_FONT_COLOR = "white"
RANK_BORDER_W = 8                     # px black stroke
RANK_BORDER_COLOR = "black"
RANK_X = "w*0.06"                     # 6% from left — NEVER MOVES
RANK_Y = "h*0.82-lh"                  # 82% from top, offset up by text height
# Entry animation: fade-in over 150ms at clip start
RANK_FADE_IN_MS = 150
# Drawtext alpha expression: fade from 0→1 over first 0.15s
# Commas inside expressions must be escaped with backslash for ffmpeg filtergraph parser
RANK_ALPHA_EXPR = "if(lt(t\\,0.150)\\,t/0.150\\,1)"

# ─── 2. CAPTION PAIRING ─────────────────────────────────────────────────────
# Caption sits directly below number, same left-aligned column
# Max 28 chars before wrap (pipelines can split on this)
CAPTION_FONT_SIZE = int(H * 0.033)    # ~64px on 1920 frame
CAPTION_FONT_COLOR = "white"
CAPTION_BORDER_W = 5
CAPTION_BORDER_COLOR = "black"
CAPTION_X = "w*0.06"                  # same column as number
CAPTION_Y = "h*0.88"                  # 88% from top — below number, above bottom
# Caption appears 200ms after number (staggered entrance)
CAPTION_FADE_IN_OFFSET_MS = 200
CAPTION_FADE_IN_MS = 200
# Caption alpha: delayed start, then fade in
# Commas escaped with backslash for ffmpeg filtergraph parser
CAPTION_ALPHA_EXPR = "if(lt(t\\,0.200)\\,0\\,if(lt(t\\,0.400)\\,(t-0.200)/0.200\\,1))"

# ─── 3. TRANSITIONS ─────────────────────────────────────────────────────────
# Hard cut between clips (no crossfade — snappy for countdown/reaction genre)
# Transition SFX: 200ms whoosh on every cut (sfx/transition.wav)
# Rank entrance: number fades in at clip start (0ms delay)
# Caption entrance: fades in at +200ms (staggered after number)
TRANSITION_SFX = SFX_DIR / "transition.wav"  # 200ms whoosh
SFX_VOLUME_DB = -3                        # -3dB — audible but not jarring
SFX_OFFSET_MS = 0                         # play at cut point (0ms offset)

# ─── 4. COLOR CONSISTENCY ────────────────────────────────────────────────────
# Two-stage pipeline: AUTO-NORMALIZE then LOCKED GRADE
#
# Stage A — auto-normalize (per-clip, computed from stats):
#   1. Extract brightness/saturation stats via ffprobe signalstats
#   2. Compute eq params to push brightness toward target
#
# Stage B — locked grade (IDENTICAL on every clip):
#   eq=contrast=1.08:saturation=1.1:brightness=0.0:gamma=0.98,
#   colorbalance=rs=0.05:gs=-0.02:bs=-0.05:rm=0.03:gm=0.0:bm=-0.03,
#   curves=preset=increase_contrast
#
# Channel signature look: warm, punchy, slightly lifted — matches reaction/pet content
# Target brightness (Y avg): 0.42-0.48 (mid-tone, neither dark nor blown)
# Target saturation: 1.1x after eq
# Bad quality handling: hqdn3d (denoise) + unsharp (sharpen) pass before grade

TARGET_Y_AVG = 0.45        # target mid-tone luminance
TARGET_CONTRAST = 1.08     # eq contrast (locked)
TARGET_SATURATION = 1.1    # eq saturation (locked)
TARGET_GAMMA = 0.98        # eq gamma (locked, slight mid-lift)

# Auto-normalization brightness range (compute per-clip delta):
# brightness_delta = (TARGET_Y_AVG - clip_y_avg) * 1.5  (scale factor for eq)
# Clamp to [-0.15, +0.15] to avoid extreme shifts
BRIGHTNESS_CLAMP = 0.15
BRIGHTNESS_SCALE = 1.5

# Locked grade filter (identical on every clip, runs after auto-brightness)
GRADE_FILTER = (
    f"eq=contrast={TARGET_CONTRAST}"
    f":saturation={TARGET_SATURATION}"
    f":brightness=0.0"        # brightness injected per-clip, set to 0.0 here as fallback
    f":gamma={TARGET_GAMMA},"
    "colorbalance=rs=0.05:gs=-0.02:bs=-0.05:rm=0.03:gm=0.0:bm=-0.03,"
    "curves=preset=increase_contrast"
)

# Repair pass for low-quality clips (runs BEFORE grade, after auto-brightness)
# Unsharp: 5x5 luma, amount 0.5, chroma 0.0 (sharpen edges without noise boost)
# HQDN3D: 2:1:1:1 (light temporal denoise — removes compression artifacts)
REPAIR_FILTER = "unsharp=5:5:0.5:5:5:0.0,hqdn3d=2:1:1:1"

# ─── Captions pool (short, one per clip) ────────────────────────────────────
REACTION_CAPTIONS = [
    "try not to laugh",
    "wait for #1 😼",
    "#1 is INSANE",
    "don't skip #1 👀",
    "the ending tho 💀",
    "number 3 broke me",
    "CHOSE VIOLENCE",
    "9 lives confirmed",
    "built different",
    "unhinged behavior",
]

# ─── AI content filter ──────────────────────────────────────────────────────
AI_USER_BLOCKLIST = [
    "ai", "aianimal", "ai.cat", "aivideo", "deepfake", "generated",
    "catlife.studio", "smol.paws", "catwithmic", "catloversclub",
    "lovelycatonline", "travelingtaiyaki", "thecatswhiskershfh",
]


# ═══════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _escape_drawtext_text(text: str) -> str:
    """Escape special characters for ffmpeg drawtext filter parser."""
    text = text.replace("\\", "\\\\")
    text = text.replace(":", "\\:")
    text = text.replace("'", "\\'")
    text = text.replace("%", "\\%")
    return text


def _font_args() -> str:
    safe_path = _FONT_PATH.replace("\\", "/").replace(":", "\\:")
    return f"fontfile='{safe_path}'"


def _probe_duration(path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True
    )
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def _clip_has_audio(path) -> bool:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=codec_type",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True
    )
    return "audio" in r.stdout


def _probe_y_avg(path) -> float:
    """Extract average luminance (Y avg) from first few seconds of clip.
    Uses signalstats filter to compute YAVG (0.0-1.0 range).
    Returns target for auto-brightness correction, or 0.45 fallback on failure.
    """
    probe_dur = min(3.0, _probe_duration(path))
    if probe_dur <= 0:
        return TARGET_Y_AVG
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
             "-t", str(probe_dur), "-vf", "signalstats", "-f", "null", "-"],
            capture_output=True, text=True, timeout=15
        )
        # Parse signalstats output: look for "YAVG=" in stderr
        yavg_values = re.findall(r'YAVG=([0-9.]+)', r.stderr)
        if yavg_values:
            # Average across frames, convert 0-255 → 0-1
            raw_avg = sum(float(v) for v in yavg_values) / len(yavg_values)
            return raw_avg / 255.0
    except Exception:
        pass
    return TARGET_Y_AVG


def _compute_brightness_delta(clip_y_avg: float) -> float:
    """Compute eq brightness parameter to push clip toward TARGET_Y_AVG.
    eq brightness range: [-1.0, 1.0], but practical range is [-0.3, 0.3]
    """
    delta = (TARGET_Y_AVG - clip_y_avg) * BRIGHTNESS_SCALE
    return max(-BRIGHTNESS_CLAMP, min(BRIGHTNESS_CLAMP, delta))


def _build_color_filter(clip_y_avg: float) -> str:
    """Build the full color normalization + grade filter chain.
    Stage A: scale → crop → eq (auto brightness) → denoise/sharpen repair
    Stage B: eq (locked grade) → colorbalance → curves
    Same recipe on every clip; only brightness delta changes.
    """
    brightness_delta = _compute_brightness_delta(clip_y_avg)
    return (
        f"scale=w={W}:h={H}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},setsar=1,fps={TARGET_FPS},"
        # Stage A: auto-normalize brightness + repair
        f"eq=contrast=1.0:saturation=1.0:brightness={brightness_delta:.4f}:gamma=1.0,"
        f"{REPAIR_FILTER},"
        # Stage B: locked grade (identical on every clip)
        f"eq=contrast={TARGET_CONTRAST}:saturation={TARGET_SATURATION}:brightness=0.0:gamma={TARGET_GAMMA},"
        f"colorbalance=rs=0.05:gs=-0.02:bs=-0.05:rm=0.03:gm=0.0:bm=-0.03,"
        f"curves=preset=increase_contrast,"
        f"format=yuv420p"
    )


def _drawtext_filter(rank: int, caption: str) -> str:
    """Build ffmpeg -vf string with rank number + caption overlays.
    Both locked to bottom-left column, staggered fade-in entrance.
    """
    font_args = _font_args()
    rank_text = _escape_drawtext_text(RANK_LABELS[rank])
    caption_text = _escape_drawtext_text(caption)

    # Rank number: bottom-left, large, white with black stroke, fade-in
    rank_dt = (
        f"drawtext={font_args}:text='{rank_text}':"
        f"fontcolor={RANK_FONT_COLOR}:fontsize={RANK_FONT_SIZE}:"
        f"borderw={RANK_BORDER_W}:bordercolor={RANK_BORDER_COLOR}:"
        f"x={RANK_X}:y={RANK_Y}:"
        f"alpha='{RANK_ALPHA_EXPR}'"
    )

    # Caption: below number, same column, staggered entrance
    cap_dt = (
        f"drawtext={font_args}:text='{caption_text}':"
        f"fontcolor={CAPTION_FONT_COLOR}:fontsize={CAPTION_FONT_SIZE}:"
        f"borderw={CAPTION_BORDER_W}:bordercolor={CAPTION_BORDER_COLOR}:"
        f"x={CAPTION_X}:y={CAPTION_Y}:"
        f"alpha='{CAPTION_ALPHA_EXPR}'"
    )

    return f"{rank_dt},{cap_dt}"


def _edit_one_clip(in_path, out_path: Path, rank: int, caption: str) -> None:
    """Process a single clip: scale, color grade, rank overlay, caption.

    Duration depends on rank: lower ranks (#5, #4) = shorter (3s),
    higher ranks (#2, #1) = longer (4-5s) for payoff moments.
    """
    duration = RANK_DURATIONS[rank]

    # Auto-normalize: probe brightness, compute correction
    clip_y_avg = _probe_y_avg(in_path)
    color_filter = _build_color_filter(clip_y_avg)
    overlay_filter = _drawtext_filter(rank, caption)

    vf = f"{color_filter},{overlay_filter}"

    # Audio: cat sounds are content. Per-clip dynaudnorm evens out volume
    # across clips without squashing dynamics like loudnorm does.
    # The single loudnorm pass runs on the final mix only.
    af = "dynaudnorm=f=150:g=15:p=0.9"

    cmd = [
        "ffmpeg", "-y",
        "-i", str(in_path),
        "-vf", vf,
        "-af", af,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
        "-t", str(duration),
        str(out_path)
    ]
    _run_ffmpeg(cmd, f"edit_clip_{rank}")


def _run_ffmpeg(cmd: list, label: str = "ffmpeg") -> None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            log.error(f"{label} FAILED (exit {r.returncode})")
            log.error(f"{label} stderr:\n{r.stderr[-2000:]}")
            raise RuntimeError(f"{label} failed (exit {r.returncode}): {r.stderr[-500:]}")
    except FileNotFoundError:
        log.error(f"{label}: ffmpeg/ffprobe binary not found on PATH")
        raise


def build_compilation(downloaded: List[Dict]) -> Path:
    """
    Assemble final compilation from downloaded clips.
    5 clips ranked #5 → #1 (hard cuts + whoosh SFX on each cut).
    """
    from state import file_hash, load_clip_hashes, save_clip_hashes

    # Clean stale files from previous runs
    for f in EDITED_DIR.glob("_*.mp4"):
        f.unlink(missing_ok=True)
    for f in EDITED_DIR.glob("_*.png"):
        f.unlink(missing_ok=True)
    for f in EDITED_DIR.glob("_inputs.txt"):
        f.unlink(missing_ok=True)

    used_hashes = set(load_clip_hashes())
    used_caps = set()

    # Sort by score (highest first) then by duration (longer = more content)
    clips = sorted(downloaded, key=lambda c: (-c.get("score", 0), -_probe_duration(c["path"])))

    parts = []
    for clip in clips:
        if len(parts) >= NUM_CLIPS:
            break

        # AI content filter — match on whole words/tokens, not arbitrary substrings
        clip_name = Path(clip['path']).stem.lower()
        source_tag = clip.get('source_tag', '').lower()
        tokens = set(re.split(r'[^a-z0-9._-]+', clip_name + ' ' + source_tag))
        stripped = re.sub(r'^[a-z]+_', '', clip_name)
        tokens.update(re.split(r'[^a-z0-9._-]+', stripped))
        is_ai = any(blocked.lower() in tokens for blocked in AI_USER_BLOCKLIST)
        if is_ai:
            log.info(f"Skipping potential AI content: {clip_name}")
            continue

        # Skip clips shorter than 2s (not enough content)
        dur = _probe_duration(clip["path"])
        if dur < 2.0:
            log.info(f"Skipping short clip ({dur:.1f}s): {Path(clip['path']).name}")
            continue

        h = file_hash(clip["path"])
        if h in used_hashes:
            log.warning(f"Duplicate hash — skipping {clip['url']}")
            continue
        used_hashes.add(h)

        rank = NUM_CLIPS - len(parts)  # 5, 4, 3, 2, 1
        avail = [c for c in REACTION_CAPTIONS if c not in used_caps] or REACTION_CAPTIONS
        caption = random.choice(avail)
        used_caps.add(caption)

        out_path = EDITED_DIR / f"_part_{rank}_{Path(clip['path']).stem}.mp4"
        clip_dur = RANK_DURATIONS[rank]
        log.info(f"Editing rank {rank}: {Path(clip['path']).name} ({dur:.1f}s → {clip_dur}s, caption: {caption})")
        _edit_one_clip(clip["path"], out_path, rank, caption)
        parts.append((rank, out_path))

    if len(parts) < NUM_CLIPS:
        raise RuntimeError(f"Need {NUM_CLIPS} unique clips, only have {len(parts)}")

    # Order: #5, #4, #3, #2, #1 (countdown)
    parts.sort(key=lambda x: -x[0])
    play_order = [p for _, p in parts]

    # ── Concat all clips (hard cuts, re-encode) ──────────────────────────────
    concat_path = EDITED_DIR / "_concat.mp4"
    list_file = EDITED_DIR / "_inputs.txt"
    list_file.write_text("\n".join(f"file '{p}'" for p in play_order))

    log.info(f"Concatenating {len(play_order)} clips (hard cuts)...")
    _run_ffmpeg([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-err_detect", "ignore_err",
        "-i", str(list_file),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
        "-max_interleave_delta", "0",
        str(concat_path)
    ], "concat")

    concat_has_audio = _clip_has_audio(concat_path)
    log.info(f"Concat has audio: {concat_has_audio}")

    # ── Add transition SFX (whoosh on each cut) ──────────────────────────────
    # We overlay 4 whoosh sounds at the cut points between the 5 clips.
    # Cut points = cumulative durations: 3s, 6s, 10s, 14s (for 3+3+4+4+5)
    #
    # Audio strategy (viral edit):
    #   1. All whoosh SFX delayed to cut points, then summed into one SFX bus
    #   2. SFX bus triggers sidechaincompress on cat audio → cat sounds DUCK
    #      when whoosh fires, then recover (attack=5ms, release=150ms)
    #   3. amix with normalize=0 → no auto-attenuation of cat audio
    #   4. Single loudnorm pass on final output only (not per-clip)
    sfx_path = TRANSITION_SFX
    if sfx_path.exists():
        cut_offsets = []
        cumulative = 0
        durations_sorted = [RANK_DURATIONS[r] for r in [5, 4, 3, 2, 1]]
        for i, d in enumerate(durations_sorted[:-1]):
            cumulative += d
            cut_offsets.append(cumulative)

        sfx_inputs = []
        sfx_delays = []
        for i, offset in enumerate(cut_offsets):
            sfx_inputs.extend(["-i", str(sfx_path)])
            sfx_delays.append(f"[{i+1}:a]adelay={offset*1000:.0f}|{offset*1000:.0f}[s{i}]")

        # Sum all delayed SFX into one bus
        sfx_sum = "".join(f"[s{i}]" for i in range(len(cut_offsets)))
        sfx_count = len(cut_offsets)

        # Build filter:
        #   1. Delay each SFX → sum into [sfx_bus]
        #   2. Sidechaincompress: [0:a] ducks when [sfx_bus] fires
        #   3. amix ducked cat + sfx_bus with normalize=0 (no auto-attenuation)
        sfx_filter = (
            ";".join(sfx_delays)
            + f";{sfx_sum}amix=inputs={sfx_count}:duration=first:normalize=0[sfx_bus]"
            # Duck cat audio: threshold=0.06, ratio=8, attack=5ms, release=150ms, makeup=1.5
            + ";[0:a][sfx_bus]sidechaincompress=threshold=0.06:ratio=8:attack=5:release=150:makeup=1.5[ducked]"
            # Mix ducked cat + SFX bus (normalize=0 keeps levels intact)
            + ";[ducked][sfx_bus]amix=inputs=2:duration=first:normalize=0[out]"
        )

        sfx_mix_path = EDITED_DIR / "_concat_sfx.mp4"
        log.info(f"Adding transition SFX at cuts: {cut_offsets} (sidechain ducking)...")
        if concat_has_audio:
            _run_ffmpeg([
                "ffmpeg", "-y",
                "-i", str(concat_path),
                *sfx_inputs,
                "-filter_complex", str(sfx_filter),
                "-map", "0:v",
                "-map", "[out]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                str(sfx_mix_path)
            ], "add_sfx")
        else:
            # No cat audio — just use SFX bus alone
            no_audio_filter = (
                ";".join(sfx_delays)
                + f";{sfx_sum}amix=inputs={sfx_count}:duration=first:normalize=0[out]"
            )
            _run_ffmpeg([
                "ffmpeg", "-y",
                "-i", str(concat_path),
                *sfx_inputs,
                "-filter_complex", str(no_audio_filter),
                "-map", "0:v",
                "-map", "[out]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                str(sfx_mix_path)
            ], "add_sfx_noaudio")
    else:
        log.warning(f"Transition SFX not found: {sfx_path} — skipping whoosh overlay")
        sfx_mix_path = concat_path

    # ── Final: single loudnorm pass on entire audio track ─────────────────────
    # This is the ONLY loudnorm in the pipeline.
    # Target -13 LUFS to match reference viral edit. TP=-0.5 matches reference.
    # LRA=7 keeps dynamics punchy without being wild.
    final = EDITED_DIR / "final.mp4"

    final_has_audio = _clip_has_audio(sfx_mix_path)
    if final_has_audio:
        log.info("Final assembly: loudnorm on full mix...")
        _run_ffmpeg([
            "ffmpeg", "-y",
            "-i", str(sfx_mix_path),
            "-af", "loudnorm=I=-13:TP=-0.5:LRA=7",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            str(final)
        ], "final_loudnorm")
    else:
        log.info("Final assembly: no audio, adding silent track...")
        _run_ffmpeg([
            "ffmpeg", "-y",
            "-i", str(sfx_mix_path),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-map", "0:v", "-map", "1:a",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            str(final)
        ], "final_silent")

    # Clean up temp
    for tmp in [concat_path, sfx_mix_path if sfx_mix_path != concat_path else None]:
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass

    # Verify final duration
    final_dur = _probe_duration(final)
    expected = sum(RANK_DURATIONS.values())
    log.info(f"Final: {final_dur:.1f}s (expected ~{expected}s), {final.stat().st_size / 1e6:.1f} MB")
    if final_dur > TARGET_TOTAL_DURATION:
        log.warning(f"Exceeds {TARGET_TOTAL_DURATION}s cap ({final_dur:.1f}s)")

    save_clip_hashes(list(used_hashes))
    log.info(f"Compilation ready: {final}")
    return final


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    from config import RAW_DIR
    clips = [{"url": f.name, "path": f, "source_tag": "test", "score": 100} for f in RAW_DIR.glob("*.mp4")]
    if len(clips) >= 5:
        print(build_compilation(clips))
    else:
        print(f"Need {NUM_CLIPS} clips in {RAW_DIR}, found {len(clips)}")
