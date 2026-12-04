"""Scene-wise faceless video (aapki likhi script se).

Script ek JSON file hoti hai (scripts/<naam>.json):
{
  "name": "insulin_teaser",
  "scenes": [
    {"voice": "Hindi voice-over line",
     "queries": ["3d human body", "anatomy"],      # Pixabay stock clip search words
     "title": "INSULIN RESISTANCE",                # upar bada text (optional)
     "pops": ["BELLY FAT", "PCOS"],                # ek-ek karke aane wale words (optional)
     "end": false}                                  # true = aakhri card (logo + title)
  ]
}
Awaaz: ELEVENLABS_API_KEY + ELEVENLABS_VOICE_ID config mein hon to aapki clone awaaz,
warna free Microsoft Hindi awaaz (edge-tts).
"""
import json
import math
import os
import re
import subprocess

import requests
from PIL import Image, ImageDraw, ImageFont

import main as m

W, H = 1080, 1920
TMP = os.path.join(m.BASE, "_sv_tmp")
FONT_DIRS = ["/usr/share/fonts/truetype/noto", os.path.join(m.BASE, "fonts"), r"C:\Windows\Fonts"]


def ensure_font():
    """GitHub runner par Hindi font na ho to install karo."""
    if any(os.path.exists(os.path.join(d, "NotoSansDevanagari-Bold.ttf")) for d in FONT_DIRS):
        return
    if os.name != "nt":
        subprocess.run("sudo apt-get install -y -qq fonts-noto-core >/dev/null 2>&1 || "
                       "(sudo apt-get update -qq && sudo apt-get install -y -qq fonts-noto-core) >/dev/null 2>&1",
                       shell=True, timeout=600)


def hfont(bold=True, size=60):
    """Devanagari font (English ke liye MixFont Roboto use karta hai)."""
    names = (["NotoSansDevanagari-Bold.ttf", "Nirmala.ttc", "NirmalaB.ttf"] if bold
             else ["NotoSansDevanagari-Regular.ttf", "Nirmala.ttc"])
    for n in names:
        for d in FONT_DIRS:
            p = os.path.join(d, n)
            if os.path.exists(p):
                try:
                    return ImageFont.truetype(p, size, layout_engine=ImageFont.Layout.RAQM)
                except Exception:
                    return ImageFont.truetype(p, size)
    return m.font(bold, size)


def _runs(text):
    """Text ko Devanagari aur baaki (English) tukdon mein baanto."""
    out = []
    for ch in text:
        dev = "\u0900" <= ch <= "\u097f" or ch in "\u200c\u200d"
        if ch == " " and out:
            out[-1][1] += ch
        elif out and out[-1][0] == dev:
            out[-1][1] += ch
        else:
            out.append([dev, ch])
    return out


class MixFont:
    """Hindi ke liye Noto Devanagari, English ke liye Roboto/DejaVu."""
    def __init__(self, bold, size):
        self.dev, self.lat, self.size = hfont(bold, size), m.font(bold, size), size

    def length(self, d, text):
        return sum(d.textlength(t, font=self.dev if dv else self.lat) for dv, t in _runs(text))

    def draw(self, d, xy, text, **kw):
        x, y = xy
        for dv, t in _runs(text):
            f = self.dev if dv else self.lat
            # English font ki baseline thodi neeche, barabar karo
            d.text((x, y + (0 if dv else int(self.size * 0.12))), t, font=f, **kw)
            x += d.textlength(t, font=f)


def mwrap(d, text, mf, maxw):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if mf.length(d, t) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="ignore")[-600:])
    return r


# ------------------------------------------------------------------ awaaz
def tts(text, out_mp3):
    key, vid = m.C("ELEVENLABS_API_KEY"), m.C("ELEVENLABS_VOICE_ID")
    if key and vid:
        try:
            r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}",
                              params={"output_format": "mp3_44100_128"},
                              headers={"xi-api-key": key, "Content-Type": "application/json"},
                              json={"text": text, "model_id": m.C("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
                                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.85}},
                              timeout=180)
            if r.ok and len(r.content) > 2000:
                open(out_mp3, "wb").write(r.content)
                m.log("Awaaz: ElevenLabs (clone)")
                return out_mp3
            m.log(f"ElevenLabs nahi chala ({r.status_code}): {r.text[:150]}")
        except Exception as e:
            m.log(f"ElevenLabs error: {str(e)[:120]}")
    import asyncio
    import edge_tts
    asyncio.run(edge_tts.Communicate(text, m.C("TTS_VOICE_HI", "hi-IN-MadhurNeural"),
                                     rate=m.C("TTS_RATE", "+0%")).save(out_mp3))
    if m.audio_seconds(out_mp3) < 0.5:
        m.free_tts(text, text, out_mp3)
    return out_mp3


# ------------------------------------------------------------------ stock clips
def find_clip(queries, out_path, used):
    """Pixabay se 3D/medical clip: animation + film dono, sabse achha resolution."""
    key = m.C("PIXABAY_API_KEY")
    if not key:
        return None
    for q in list(queries) + ["3d human body", "medical animation", "blue science background"]:
        try:
            r = requests.get("https://pixabay.com/api/videos/", params={
                "key": key, "q": q, "safesearch": "true", "per_page": 40, "video_type": "all"}, timeout=60)
            hits = [h for h in r.json().get("hits", []) if h["id"] not in used and h.get("duration", 0) >= 4]
            hits.sort(key=lambda h: -(h.get("likes", 0) + h.get("downloads", 0) / 50))
            for h in hits[:6]:
                vs = h["videos"]
                v = next((vs[k] for k in ("large", "medium", "small") if vs.get(k, {}).get("url")), None)
                if not v:
                    continue
                data = requests.get(v["url"], timeout=180, headers=m.UA).content
                if len(data) < 80_000:
                    continue
                open(out_path, "wb").write(data)
                used.add(h["id"])
                m.log(f"Clip '{q}' -> pixabay {h['id']}")
                return out_path
        except Exception as e:
            m.log(f"Clip '{q}' nahi mila: {str(e)[:80]}")
    return None


def clip_part(clip, seconds, out_path, start=0.0, dim=0.0):
    """Clip ko 9:16 mein: beech mein poora video, peeche usi ka blur. Clip na ho to gehra neela background."""
    ff = m.ffmpeg_exe()
    if clip:
        flt = ("[0:v]split[a][b];"
               f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=25:2,"
               f"eq=brightness={-0.22 - dim}[bg];"
               f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease,eq=brightness={-dim}[fg];"
               "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=yuv420p[v]")
        src = ["-ss", f"{start:.2f}", "-stream_loop", "-1", "-i", clip]
    else:
        flt = "[0:v]fps=30,format=yuv420p[v]"
        src = ["-f", "lavfi", "-i", f"color=c=0x0b1f3a:s={W}x{H}"]
    run([ff, "-y"] + src + ["-filter_complex", flt, "-map", "[v]", "-t", f"{seconds:.2f}", "-r", "30",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-an", out_path])
    return out_path


# ------------------------------------------------------------------ text layers (transparent PNG)
def _center_lines(d, lines, f, y, fill, lh, **kw):
    for ln in lines:
        f.draw(d, ((W - f.length(d, ln)) / 2, y), ln, fill=fill, **kw)
        y += lh
    return y


def logo_png(path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    lg = m.find_logo()
    if lg:
        lg = lg.copy()
        lg.thumbnail((250, 90), Image.LANCZOS)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([40, 60, 40 + lg.width + 24, 60 + lg.height + 16], 14, fill=(255, 255, 255, 235))
        img.paste(lg, (52, 68), lg)
    img.save(path)
    return path


def title_png(text, path, color=(249, 115, 22)):
    """Upar bada heading (jaise INSULIN RESISTANCE)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for size in (110, 96, 84, 72, 62):
        f = MixFont(True, size)
        lines = mwrap(d, text, f, W - 140)
        if len(lines) <= 2:
            break
    lh = int(size * 1.2)
    boxh = len(lines) * lh + 50
    y0 = 300
    d.rounded_rectangle([50, y0, W - 50, y0 + boxh], 30, fill=(10, 20, 40, 200))
    d.rounded_rectangle([50, y0 + boxh - 12, W - 50, y0 + boxh], 6, fill=color + (255,))
    _center_lines(d, lines, f, y0 + 20, (255, 255, 255), lh)
    img.save(path)
    return path


def subtitle_png(text, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for size in (68, 62, 56, 50):
        f = MixFont(True, size)
        lines = mwrap(d, text, f, W - 160)
        if len(lines) <= 2:
            break
    lh = int(size * 1.45)
    boxh = len(lines) * lh + 40
    y0 = 1430
    d.rounded_rectangle([60, y0, W - 60, y0 + boxh], 26, fill=(0, 0, 0, 170))
    _center_lines(d, lines, f, y0 + 14, (255, 230, 90), lh, stroke_width=3, stroke_fill=(0, 0, 0))
    img.save(path)
    return path


def end_png(title, sub, path):
    """Aakhri card: bada logo + series naam + COMING SOON."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, H], fill=(8, 20, 40, 150))
    y = 430
    lg = m.find_logo()
    if lg:
        lg = lg.copy()
        lg.thumbnail((620, 250), Image.LANCZOS)
        x = (W - lg.width - 60) // 2
        d.rounded_rectangle([x, y, x + lg.width + 60, y + lg.height + 44], 30, fill=(255, 255, 255, 245))
        img.paste(lg, (x + 30, y + 22), lg)
        y += lg.height + 130
    f1 = MixFont(True, 80)
    y = _center_lines(d, mwrap(d, title, f1, W - 120), f1, y, (255, 255, 255), 100) + 30
    if sub:
        f2 = MixFont(True, 92)
        tw = f2.length(d, sub)
        d.rounded_rectangle([(W - tw) / 2 - 40, y - 10, (W + tw) / 2 + 40, y + 130], 26, fill=(249, 115, 22, 255))
        f2.draw(d, ((W - tw) / 2, y + 2), sub, fill=(255, 255, 255))
    img.save(path)
    return path


def chunks(text, max_words=5):
    """Subtitle ke chhote tukde: viraam (, । ? —) par todo, 5 shabd se lambe na hon."""
    out = []
    for piece in re.split(r"(?<=[,।?!—])\s*", text.strip()):
        words = piece.split()
        n = max(1, math.ceil(len(words) / max_words))
        size = math.ceil(len(words) / n) if words else 0
        for i in range(n):
            w = words[i * size:(i + 1) * size]
            if w:
                out.append(" ".join(w))
    return out


# ------------------------------------------------------------------ main builder
def make_scene_video(spec, out_path, clip_finder=None, voice=None):
    os.makedirs(TMP, exist_ok=True)
    ensure_font()
    ff = m.ffmpeg_exe()
    clip_finder = clip_finder or find_clip
    voice = voice or tts
    used, parts, auds, layers = set(), [], [], []
    t = 0.0
    logo_layer = [logo_png(os.path.join(TMP, "logo.png")), 0, None]
    layers.append(logo_layer)
    for i, sc in enumerate(spec["scenes"]):
        mp3 = voice(sc["voice"], os.path.join(TMP, f"a{i}.mp3"))
        adur = m.audio_seconds(mp3)
        dur = adur + float(sc.get("pad", 0.45))
        auds.append((mp3, dur))
        # 6 second se lambe scene mein 2 clip
        n = 1 if dur <= 7 else 2
        for k in range(n):
            clip = clip_finder(sc.get("queries") or ["3d human body"], os.path.join(TMP, f"c{i}_{k}.mp4"), used)
            parts.append(clip_part(clip, dur / n, os.path.join(TMP, f"p{i}_{k}.mp4"),
                                   dim=0.15 if sc.get("end") else 0.0))
        if sc.get("end"):
            logo_layer[2] = t
            layers.append((end_png(sc.get("title", ""), sc.get("sub", ""), os.path.join(TMP, f"e{i}.png")), t, t + dur))
        else:
            pops = sc.get("pops") or []
            if pops:
                p0 = t + float(sc.get("pops_from", 0.0)) * adur
                step = (t + adur - p0) / len(pops)
                for j, p in enumerate(pops):
                    end = p0 + (j + 1) * step if j < len(pops) - 1 else t + dur
                    layers.append((title_png(p, os.path.join(TMP, f"t{i}_{j}.png"),
                                             (220, 38, 38) if j % 2 else (249, 115, 22)), p0 + j * step, end))
                if sc.get("title") and p0 > t + 0.5:
                    layers.append((title_png(sc["title"], os.path.join(TMP, f"t{i}.png")), t, p0))
            elif sc.get("title"):
                layers.append((title_png(sc["title"], os.path.join(TMP, f"t{i}.png")), t, t + dur))
            # subtitles: awaaz ki lambai ke hisaab se
            cs = chunks(sc["voice"])
            total = sum(len(c) for c in cs) or 1
            ct = t + 0.05
            for j, c in enumerate(cs):
                cd = adur * len(c) / total
                layers.append((subtitle_png(c, os.path.join(TMP, f"s{i}_{j}.png")), ct, ct + cd))
                ct += cd
        t += dur

    # 1) saare clip parts jod do
    lst = os.path.join(TMP, "parts.txt")
    open(lst, "w").write("".join(f"file '{os.path.abspath(p)}'\n" for p in parts))
    base = os.path.join(TMP, "base.mp4")
    run([ff, "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base])

    # 2) text/logo layers upar lagao (ek pass)
    ins, flt, last = ["-i", base], [], "[0:v]"
    layers = [tuple(x) for x in layers]
    for k, (png, a, b) in enumerate(layers, start=1):
        ins += ["-loop", "1", "-t", f"{t:.2f}", "-i", png]
        en = f":enable='between(t,{a:.2f},{b:.2f})'" if b is not None else ""
        flt.append(f"{last}[{k}:v]overlay=0:0{en}[v{k}]")
        last = f"[v{k}]"
    flt[-1] = flt[-1].rsplit("[", 1)[0] + ",format=yuv420p[vout]"

    # 3) awaaz: har scene ki awaaz + uske baad thoda silence
    aflt, alabels = [], []
    for k, (mp3, dur) in enumerate(auds):
        idx = len(layers) + 1 + k
        ins += ["-i", mp3]
        aflt.append(f"[{idx}:a]aresample=44100,apad,atrim=0:{dur:.2f}[a{k}]")
        alabels.append(f"[a{k}]")
    aflt.append("".join(alabels) + f"concat=n={len(auds)}:v=0:a=1[aout]")
    music = os.path.join(m.BASE, "music.mp3")
    if os.path.exists(music):
        ins += ["-stream_loop", "-1", "-i", music]
        midx = len(layers) + 1 + len(auds)
        aflt[-1] = aflt[-1].replace("[aout]", "[voice]")
        aflt.append(f"[{midx}:a]volume=0.08[m];[voice][m]amix=inputs=2:duration=first:dropout_transition=0[aout]")
    run([ff, "-y"] + ins + ["-filter_complex", ";".join(flt + aflt), "-map", "[vout]", "-map", "[aout]",
                           "-t", f"{t:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_path])
    m.log(f"Scene video ban gaya: {out_path} ({t:.1f} sec)")
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    return out_path


def from_file(path):
    spec = json.load(open(path if os.path.isabs(path) else os.path.join(m.BASE, path), encoding="utf-8"))
    name = re.sub(r"[^a-z0-9_]+", "_", spec.get("name", "video").lower())
    out = os.path.join(m.OUT, f"series_{name}.mp4")
    return make_scene_video(spec, out)
