"""Folder wale videos: laptop ke 'health coach vedio' folder se aaye videos ko
caption ke saath YouTube Shorts + Facebook + Instagram Reel par daalna.

Video GitHub par videos/inbox/ mein aata hai (Claude ka scheduled task laptop se laata hai).
Yahan: Gemini video dekh kar caption likhta hai -> YouTube (API) -> Make.com webhook (FB + IG Reel).
Har platform ka status videos/posted.json mein - koi video do baar post nahi hota.
"""
import datetime as dt
import json
import os
import re
import time
import urllib.parse

import requests

import main as m

INBOX = os.path.join(m.BASE, "videos", "inbox")
LEDGER = os.path.join(m.BASE, "videos", "posted.json")
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")


def load_ledger():
    try:
        return json.load(open(LEDGER, encoding="utf-8"))
    except Exception:
        return {}


def save_ledger(d):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    json.dump(d, open(LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def raw_url(name):
    repo = os.environ.get("GITHUB_REPOSITORY") or m.C("GITHUB_REPO", "sanjaydrden-bot/health-coach-agent")
    return f"https://raw.githubusercontent.com/{repo}/main/videos/inbox/{urllib.parse.quote(name)}"


# ------------------------------------------------------------------ caption (Gemini video dekh kar)
CAPTION_PROMPT = """You are the social media writer for "The Health Coach" (Indore, India), a health & wellness page.
Watch and listen to this short video carefully. Then write the post for Instagram Reel, Facebook and YouTube Shorts.

Rules:
- Language: natural Hinglish in Roman letters (like Indian Instagram health pages). Simple words.
- Caption: first line = strong hook (question or surprising fact from the video) with 1 emoji.
  Then 2-4 short lines summarising the video's key points (use the video's own content, do not invent facts).
  Then a CTA: "Aise hi health tips ke liye @thehealthcoach03 ko follow karein" and
  "Consultation ke liye Call/WhatsApp: {phone}".
- Never mention any doctor's name. No guaranteed cures, no medicine advice, no fear-mongering.
- Hashtags: 12-15 relevant ones mixing Hindi/English health tags (#healthtips #hindihealthtips #indore etc).
- Title: catchy YouTube Shorts title, max 70 characters, Hinglish, no hashtags.

Return ONLY JSON:
{{"title": "...", "caption": "...", "hashtags": ["#a", "#b"]}}"""


def _upload_to_gemini(path):
    key = m.C("GEMINI_API_KEY")
    size = os.path.getsize(path)
    mime = "video/mp4" if path.lower().endswith((".mp4", ".m4v")) else (
        "video/quicktime" if path.lower().endswith(".mov") else "video/webm")
    start = requests.post(
        "https://generativelanguage.googleapis.com/upload/v1beta/files",
        headers={"x-goog-api-key": key, "X-Goog-Upload-Protocol": "resumable",
                 "X-Goog-Upload-Command": "start", "X-Goog-Upload-Header-Content-Length": str(size),
                 "X-Goog-Upload-Header-Content-Type": mime, "Content-Type": "application/json"},
        json={"file": {"display_name": os.path.basename(path)[:100]}}, timeout=60)
    up_url = start.headers.get("X-Goog-Upload-URL")
    if not up_url:
        raise RuntimeError(f"Gemini upload start {start.status_code}: {start.text[:150]}")
    with open(path, "rb") as fh:
        r = requests.post(up_url, headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize",
                                           "Content-Length": str(size)}, data=fh, timeout=600)
    f = r.json()["file"]
    for _ in range(60):  # video process hone ka intezaar
        if f.get("state") == "ACTIVE":
            return f
        if f.get("state") == "FAILED":
            raise RuntimeError("Gemini video process nahi kar paya")
        time.sleep(5)
        f = requests.get(f"https://generativelanguage.googleapis.com/v1beta/{f['name']}",
                         headers={"x-goog-api-key": key}, timeout=60).json()
    raise RuntimeError("Gemini video processing timeout")


def make_caption(path):
    phone = m.C("PHONE", "8982264044")
    prompt = CAPTION_PROMPT.format(phone=phone)
    try:
        f = _upload_to_gemini(path)
        key = m.C("GEMINI_API_KEY")
        err = None
        for model in m.gemini_models():
            if model.startswith("gemma"):
                continue
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json={"contents": [{"parts": [{"file_data": {"mime_type": f["mimeType"], "file_uri": f["uri"]}},
                                              {"text": prompt}]}],
                      "generationConfig": {"temperature": 0.7}}, timeout=300)
            if r.status_code != 200:
                err = f"{model} {r.status_code}"
                continue
            txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            d = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
            if d.get("caption") and d.get("title"):
                m.log(f"Video caption bana ({model}): {d['title']}")
                return d
        raise RuntimeError(err or "caption khali")
    except Exception as e:
        m.log(f"Gemini video caption nahi bana ({str(e)[:120]}) - simple caption use hoga")
        title = re.sub(r"[_\-]+", " ", os.path.splitext(os.path.basename(path))[0]).strip()[:70] or "Health Tip"
        return {"title": title,
                "caption": (f"{title} 🌿\n\nPoori jaankari video mein dekhiye.\n\n"
                            f"Aise hi health tips ke liye @thehealthcoach03 ko follow karein.\n"
                            f"Consultation ke liye Call/WhatsApp: {phone}"),
                "hashtags": ["#healthtips", "#hindihealthtips", "#thehealthcoach", "#indore", "#healthylifestyle",
                             "#fitness", "#nutrition", "#reels", "#shorts"]}


# ------------------------------------------------------------------ publish
def post_to_make(name, title, caption):
    url = m.C("MAKE_WEBHOOK_URL")
    if not url:
        raise RuntimeError("MAKE_WEBHOOK_URL nahi hai")
    payload = {"type": "video", "date": dt.date.today().isoformat(), "title": title,
               "caption": caption, "video_url": raw_url(name), "image_url": ""}
    r = requests.post(url, json=payload, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(f"Make webhook {r.status_code}: {r.text[:120]}")


def raw_ready(name, tries=12):
    """GitHub raw link par video aa gaya ho tabhi Make ko bhejo."""
    for _ in range(tries):
        try:
            r = requests.head(raw_url(name), timeout=30, allow_redirects=True)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(10)
    return False


def cmd_videos():
    if not os.path.isdir(INBOX):
        return
    led = load_ledger()
    files = sorted(f for f in os.listdir(INBOX) if f.lower().endswith(VIDEO_EXT))
    todo = [f for f in files if not led.get(f, {}).get("done")]
    if not todo:
        return
    m.log(f"Folder wale videos: {len(todo)} naye")
    for i, name in enumerate(todo):
        path = os.path.join(INBOX, name)
        rec = led.setdefault(name, {"added": dt.datetime.now().isoformat(timespec="minutes")})
        if not rec.get("caption"):
            d = make_caption(path)
            tags = " ".join(t if t.startswith("#") else "#" + t for t in d.get("hashtags", [])[:15])
            rec["title"] = d["title"][:90]
            rec["caption"] = d["caption"].strip() + ("\n\n" + tags if tags else "")
            save_ledger(led)
        if not rec.get("youtube") and m.C("POST_TO_YOUTUBE", "yes").lower() == "yes":
            try:
                rec["youtube"] = m.publish_youtube(path, rec["title"], rec["caption"])
                m.log(f"YouTube par gaya: {rec['youtube']}")
            except Exception as e:
                rec["youtube_error"] = str(e)[:200]
                m.log(f"YouTube video upload nahi hua: {e}")
            save_ledger(led)
        if not rec.get("make"):
            try:
                if not raw_ready(name):
                    raise RuntimeError("GitHub raw link abhi tayyar nahi")
                post_to_make(name, rec["title"], rec["caption"])
                rec["make"] = dt.datetime.now().isoformat(timespec="minutes")
                m.log("Facebook + Instagram ke liye Make ko bheja")
            except Exception as e:
                rec["make_error"] = str(e)[:200]
                m.log(f"Make ko video nahi gaya: {e}")
            save_ledger(led)
        yt_ok = rec.get("youtube") or m.C("POST_TO_YOUTUBE", "yes").lower() != "yes"
        rec["tries"] = rec.get("tries", 0) + 1
        if (yt_ok and rec.get("make")) or rec["tries"] >= 6:
            rec["done"] = dt.datetime.now().isoformat(timespec="minutes")
        save_ledger(led)
        if i < len(todo) - 1:
            time.sleep(120)  # Instagram ek saath kai post par rok lagata hai


def prune_videos(days=15):
    """Post ho chuke purane videos repo se hatao (record posted.json mein rehta hai)."""
    led = load_ledger()
    cutoff = dt.datetime.now() - dt.timedelta(days=days)
    for name, rec in led.items():
        p = os.path.join(INBOX, name)
        try:
            if rec.get("done") and os.path.exists(p) and dt.datetime.fromisoformat(rec["done"]) < cutoff:
                os.remove(p)
        except Exception:
            pass
