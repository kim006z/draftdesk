"""Build the DraftDesk demo video from live screenshots plus narration.

Each segment is one screenshot (or a generated card) that slowly pushes in while
the narration for that segment plays; segments are concatenated at the end.
"""

from __future__ import annotations

import pathlib
import subprocess

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
BG = (8, 12, 21)
TEXT = (232, 238, 252)
MUTED = (143, 163, 196)
ACCENT = (56, 189, 248)
WARM = (251, 146, 60)

ROOT = pathlib.Path(__file__).resolve().parents[1]
MEDIA = ROOT / "media"
SHOTS = ROOT.parent.parent.parent / "browser"
OUT = MEDIA / "clips"

SANS_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def card(title: str, lines: list[tuple[str, int, tuple[int, int, int]]], footer: str = "") -> Image.Image:
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    # accent glow
    for i in range(60):
        alpha = int(18 * (1 - i / 60))
        draw.ellipse(
            [W // 2 - 700 - i * 6, -420 - i * 4, W // 2 + 700 + i * 6, 420 + i * 4],
            fill=(11 + alpha, 22 + alpha, 40 + alpha),
        )
    draw.rounded_rectangle([120, 210, 190, 282], radius=16, fill=ACCENT)
    draw.line([(138, 268), (155, 226), (172, 268)], fill=BG, width=6, joint="curve")

    y = 330
    draw.text((120, y), title, font=font(SANS_BOLD, 86), fill=TEXT)
    y += 130
    for text, size, colour in lines:
        draw.text((120, y), text, font=font(SANS_BOLD if size > 34 else SANS, size), fill=colour)
        y += int(size * 1.55)
    if footer:
        draw.text((120, H - 120), footer, font=font(SANS, 26), fill=MUTED)
    return image


def frame_from_screenshot(path: pathlib.Path, focus: tuple[float, float], caption: str) -> Image.Image:
    """Full-width screenshot on a 1080p canvas with a caption band underneath."""

    shot = Image.open(path).convert("RGB")
    # the browser's own status tooltip sits in the last few pixels of the capture
    shot = shot.crop((0, 0, shot.width, shot.height - 16))
    width = W
    height = int(shot.height * (width / shot.width))
    shot = shot.resize((width, height), Image.LANCZOS)

    canvas = Image.new("RGB", (W, H), BG)
    canvas.paste(shot, (0, 0))

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, height, W, H], fill=(10, 15, 26))
    draw.rectangle([0, height, W, height + 4], fill=ACCENT)
    draw.text((40, height + 42), caption, font=font(SANS_BOLD, 36), fill=TEXT)
    return canvas


def audio_seconds(path: pathlib.Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def render_segment(index: int, image: Image.Image, audio: pathlib.Path, pad: float) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    still = OUT / f"segment-{index}.png"
    image.save(still)
    duration = audio_seconds(audio) + pad
    clip = OUT / f"segment-{index}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(still), "-i", str(audio),
            "-t", f"{duration:.2f}",
            "-vf", "zoompan=z='1+0.00018*on':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=30",
            "-af", f"adelay=300|300,apad=pad_dur={pad:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-shortest", str(clip),
        ],
        check=True, capture_output=True,
    )
    print(f"segment {index}: {duration:.1f}s")
    return clip


def main() -> None:
    clips = []

    title = card(
        "DraftDesk",
        [
            ("Draft intelligence for League of Legends coaches", 36, MUTED),
            ("", 10, MUTED),
            ("1,678 drafts · 725 series · 44 teams", 34, ACCENT),
            ("GRID data, LCK · LEC · LCS · LTA 2025-2026", 28, MUTED),
        ],
        footer="Cloud9 x JetBrains — Sky's The Limit 2026 · Category 2",
    )
    clips.append(render_segment(1, title, MEDIA / "vo1.mp3", 0.9))

    scout = frame_from_screenshot(
        SHOTS / "draftdesk-scout-t1-2026-12-17-200831.png",
        focus=(0.36, 0.5),
        caption="Scout — T1's real draft tendencies, with sample sizes",
    )
    clips.append(render_segment(2, scout, MEDIA / "vo2.mp3", 0.7))

    draft = frame_from_screenshot(
        SHOTS / "draftdesk-draftroom-2026-12-17-200839.png",
        focus=(0.62, 0.5),
        caption="Draft Room — Fearless rules, ban value, what they take instead",
    )
    clips.append(render_segment(3, draft, MEDIA / "vo3.mp3", 0.7))

    evidence = frame_from_screenshot(
        SHOTS / "draftdesk-evidence-2026-12-17-200928.png",
        focus=(0.5, 0.35),
        caption="Evidence — forward validation, calibration, rolling-scouting hit rates",
    )
    clips.append(render_segment(4, evidence, MEDIA / "vo4.mp3", 0.7))

    outro = card(
        "Try it",
        [
            ("kim006z.github.io/draftdesk", 46, ACCENT),
            ("github.com/kim006z/draftdesk", 34, TEXT),
            ("", 10, MUTED),
            ("Static site · NumPy pipeline · 113 tests · PyCharm inspections", 28, MUTED),
        ],
        footer="GRID match data is used under the hackathon licence and is not redistributed.",
    )
    clips.append(render_segment(5, outro, MEDIA / "vo5.mp3", 2.2))

    listing = OUT / "clips.txt"
    listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips))
    final = MEDIA / "draftdesk-demo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(final)],
        check=True, capture_output=True,
    )
    print("wrote", final, f"{audio_seconds(final):.1f}s")


if __name__ == "__main__":
    main()
