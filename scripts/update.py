#!/usr/bin/env python3
"""
원스휴먼 디스코드 공지 → 한국어 번역 → 게시판 데이터(docs/data/posts.json) 갱신.

필요한 환경변수 (GitHub Secrets 에 등록):
  DISCORD_BOT_TOKEN  디스코드 봇 토큰
  DEEPL_API_KEY      DeepL API 키 (무료 키는 끝이 ':fx')

설정: config.json (채널 ID와 분류)
"""
import hashlib
import html
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
GLOSSARY_PATH = ROOT / "glossary.tsv"
STATE_PATH = ROOT / "data" / "state.json"
POSTS_PATH = ROOT / "docs" / "data" / "posts.json"
MEDIA_DIR = ROOT / "docs" / "media"

DISCORD_API = "https://discord.com/api/v10"
MAX_IMAGE_BYTES = 8 * 1024 * 1024


# ---------------------------------------------------------------- utils
def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- discord
class Discord:
    def __init__(self, token):
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bot {token}"
        self.s.headers["User-Agent"] = "OnceHumanKoNews (https://github.com, 1.0)"

    def get(self, path, **params):
        for _ in range(5):
            r = self.s.get(DISCORD_API + path, params=params, timeout=30)
            if r.status_code == 429:
                wait = float(r.json().get("retry_after", 2))
                log(f"  rate limited, {wait:.1f}s 대기")
                time.sleep(wait + 0.5)
                continue
            if r.status_code in (401, 403):
                raise SystemExit(
                    f"디스코드 접근 거부 ({r.status_code}) {path}: 봇 토큰, 채널 ID, "
                    "봇의 채널 보기/메시지 기록 보기 권한을 확인하세요."
                )
            r.raise_for_status()
            return r.json()
        raise RuntimeError("디스코드 요청이 계속 제한됨")


def message_text(msg):
    """본문 + 임베드를 하나의 마크다운 텍스트로."""
    parts = []
    if msg.get("content"):
        parts.append(msg["content"])
    for e in msg.get("embeds", []):
        if e.get("title"):
            parts.append(f"**{e['title']}**")
        if e.get("description"):
            parts.append(e["description"])
        for f in e.get("fields", []):
            parts.append(f"**{f.get('name', '')}**\n{f.get('value', '')}")
        if e.get("footer", {}).get("text"):
            parts.append(f"-# {e['footer']['text']}")
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def message_images(msg):
    urls = []
    for a in msg.get("attachments", []):
        if (a.get("content_type") or "").startswith("image/"):
            urls.append(a["url"])
    for e in msg.get("embeds", []):
        for key in ("image", "thumbnail"):
            u = (e.get(key) or {}).get("url")
            if u and u not in urls and e.get("type") != "gifv":
                urls.append(u)
    return urls


def download_image(url, msg_id, n):
    ext = re.search(r"\.(png|jpe?g|gif|webp)(?:\?|$)", url, re.I)
    ext = ext.group(1).lower() if ext else "png"
    name = f"{msg_id}_{n}.{ext}"
    dest = MEDIA_DIR / name
    if dest.exists():
        return f"media/{name}"
    try:
        r = requests.get(url, timeout=30, stream=True)
        r.raise_for_status()
        data = b""
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > MAX_IMAGE_BYTES:
                log(f"  이미지가 너무 커서 링크로만 둡니다: {url[:60]}")
                return url
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return f"media/{name}"
    except Exception as ex:  # noqa: BLE001
        log(f"  이미지 저장 실패 ({ex}); 원본 링크 사용")
        return url


# ---------------------------------------------------------------- translation
PROTECT_RE = re.compile(
    r"```.*?```"                    # 코드 블록
    r"|`[^`\n]+`"                   # 인라인 코드
    r"|https?://[^\s<>()]+"         # URL
    r"|<a?:\w+:\d+>"                # 커스텀 이모지
    r"|<(?:@[!&]?|#)\d+>"           # 멘션 / 채널
    r"|<t:\d+(?::[tTdDfFR])?>"      # 디스코드 타임스탬프
    r"|<id:\w+>"
    r"|:[a-z0-9_]+:"                # :shortcode:
    r"|\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6,}\b",  # 리딤 코드처럼 보이는 것
    re.S,
)
MD_TO_TAG = [
    (re.compile(r"\*\*(.+?)\*\*"), "b"),
    (re.compile(r"__(.+?)__"), "u"),
    (re.compile(r"~~(.+?)~~"), "s"),
    (re.compile(r"\|\|(.+?)\|\|"), "sp"),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), "i"),
]
TAG_TO_MD = {"b": "**", "u": "__", "s": "~~", "sp": "||", "i": "*"}
LINE_PREFIX_RE = re.compile(r"^(\s*(?:#{1,3}\s+|-#\s+|>{1,3}\s+|[-*•]\s+|\d+[.)]\s+)*)")
LETTER_RE = re.compile(r"[A-Za-z]{2,}")


def to_xml(text):
    """한 줄을 DeepL XML 입력으로: 보호 토큰은 <x>로 감싸 번역 제외."""
    keep = []

    def stash(m):
        keep.append(m.group(0))
        return f"\ue000{len(keep) - 1}\ue001"

    t = PROTECT_RE.sub(stash, text)
    t = html.escape(t, quote=False)
    for rx, tag in MD_TO_TAG:
        t = rx.sub(lambda m, tag=tag: f"<{tag}>{m.group(1)}</{tag}>", t)
    t = re.sub(
        r"\ue000(\d+)\ue001",
        lambda m: f"<x>{html.escape(keep[int(m.group(1))], quote=False)}</x>",
        t,
    )
    return t


def from_xml(t):
    t = re.sub(r"<x>(.*?)</x>", lambda m: "\ue002" + m.group(1) + "\ue003", t, flags=re.S)
    for tag, md in TAG_TO_MD.items():
        t = re.sub(rf"<{tag}>\s*(.*?)\s*</{tag}>", lambda m, md=md: f"{md}{m.group(1)}{md}", t, flags=re.S)
    t = re.sub(r"</?[a-z]+>", "", t)  # 혹시 남은 태그 정리
    t = html.unescape(t)
    return t.replace("\ue002", "").replace("\ue003", "")


class Translator:
    def __init__(self, key, state):
        self.key = key
        self.base = "https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com"
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"DeepL-Auth-Key {key}"
        self.state = state
        self.glossary_id = None
        self.chars = 0

    def ensure_glossary(self):
        if not GLOSSARY_PATH.exists():
            return
        rows = []
        for line in GLOSSARY_PATH.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#") or "\t" not in line:
                continue
            src, dst = line.split("\t", 1)
            if src.strip() and dst.strip():
                rows.append(f"{src.strip()}\t{dst.strip()}")
        if not rows:
            return
        entries = "\n".join(rows)
        digest = hashlib.sha256(entries.encode()).hexdigest()[:16]
        g = self.state.get("glossary") or {}
        if g.get("hash") == digest and g.get("id"):
            self.glossary_id = g["id"]
            return
        if g.get("id"):
            self.s.delete(f"{self.base}/v2/glossaries/{g['id']}", timeout=30)
        r = self.s.post(
            f"{self.base}/v2/glossaries",
            json={"name": "oncehuman-ko", "source_lang": "en", "target_lang": "ko",
                  "entries": entries, "entries_format": "tsv"},
            timeout=30,
        )
        if r.ok:
            self.glossary_id = r.json()["glossary_id"]
            self.state["glossary"] = {"hash": digest, "id": self.glossary_id}
            log(f"용어집 갱신 ({len(rows)}개 항목)")
        else:
            log(f"용어집 생성 실패, 용어집 없이 번역합니다: {r.status_code} {r.text[:200]}")

    def _call(self, texts):
        body = {
            "text": texts, "source_lang": "EN", "target_lang": "KO",
            "tag_handling": "xml", "ignore_tags": ["x"], "preserve_formatting": True,
        }
        if self.glossary_id:
            body["glossary_id"] = self.glossary_id
        for _ in range(5):
            r = self.s.post(f"{self.base}/v2/translate", json=body, timeout=60)
            if r.status_code in (429, 529):
                time.sleep(5)
                continue
            if r.status_code == 456:
                raise QuotaExceeded()
            if r.status_code == 403:
                raise SystemExit("DeepL 키가 올바르지 않습니다 (403).")
            r.raise_for_status()
            self.chars += sum(len(t) for t in texts)
            return [t["text"] for t in r.json()["translations"]]
        raise RuntimeError("DeepL 요청이 계속 제한됨")

    def translate_markdown(self, text):
        lines = text.split("\n")
        jobs = []  # (line index, prefix, xml)
        in_code = False
        for i, line in enumerate(lines):
            if line.strip().startswith("```"):
                in_code = not in_code if line.strip().count("```") == 1 else in_code
                continue
            if in_code:
                continue
            prefix = LINE_PREFIX_RE.match(line).group(1)
            rest = line[len(prefix):]
            if not LETTER_RE.search(PROTECT_RE.sub("", rest)):
                continue  # 번역할 글자가 없는 줄 (이모지, 링크, 코드 등)
            jobs.append((i, prefix, to_xml(rest)))
        out = list(lines)
        for start in range(0, len(jobs), 40):
            batch = jobs[start:start + 40]
            results = self._call([j[2] for j in batch])
            for (i, prefix, _), res in zip(batch, results):
                out[i] = prefix + from_xml(res)
        return "\n".join(out)


class QuotaExceeded(Exception):
    pass


# ---------------------------------------------------------------- main
def main():
    config = load_json(CONFIG_PATH, None)
    if not config or not config.get("channels"):
        raise SystemExit("config.json 에 channels 를 설정하세요.")
    channels = [c for c in config["channels"] if str(c.get("id", "")).isdigit()]
    if not channels:
        raise SystemExit("config.json 의 채널 ID가 비어 있습니다 (숫자 ID를 넣어 주세요).")

    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    key = os.environ.get("DEEPL_API_KEY", "").strip()
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN 이 설정되지 않았습니다.")
    if not key:
        raise SystemExit("DEEPL_API_KEY 가 설정되지 않았습니다.")

    state = load_json(STATE_PATH, {})
    posts = {p["id"]: p for p in load_json(POSTS_PATH, {"posts": []})["posts"]}
    discord = Discord(token)
    tr = Translator(key, state)
    tr.ensure_glossary()

    fetch_limit = int(config.get("fetch_limit", 30))
    changed = 0
    try:
        for ch in channels:
            cid = str(ch["id"])
            info = discord.get(f"/channels/{cid}")
            guild = info.get("guild_id", "@me")
            log(f"#{info.get('name', cid)} ({ch.get('category', '')}) 확인 중")
            msgs = discord.get(f"/channels/{cid}/messages", limit=min(fetch_limit, 100))
            for msg in reversed(msgs):  # 오래된 것부터
                if msg.get("type") not in (0, 19, 20):  # 일반/답장/명령 결과만
                    continue
                text = message_text(msg)
                images = message_images(msg)
                if not text and not images:
                    continue
                old = posts.get(msg["id"])
                edited = msg.get("edited_timestamp")
                if old and old.get("edited") == edited and old.get("source") == text:
                    continue
                log(f"  번역: {msg['id']} {text[:50]!r}")
                ko = tr.translate_markdown(text) if text else ""
                author = msg.get("author", {})
                posts[msg["id"]] = {
                    "id": msg["id"],
                    "category": ch.get("category", "공지"),
                    "channel": info.get("name", ""),
                    "author": author.get("global_name") or author.get("username", ""),
                    "timestamp": msg["timestamp"],
                    "edited": edited,
                    "source": text,
                    "ko": ko,
                    "images": [download_image(u, msg["id"], n) for n, u in enumerate(images)],
                    "link": f"https://discord.com/channels/{guild}/{cid}/{msg['id']}",
                }
                changed += 1
    except QuotaExceeded:
        log("DeepL 월 무료 한도를 넘었습니다. 지금까지 번역한 것만 저장합니다.")

    keep = int(config.get("keep", 500))
    ordered = sorted(posts.values(), key=lambda p: p["timestamp"], reverse=True)[:keep]
    save_json(POSTS_PATH, {"posts": ordered})
    # 마지막 확인 시각 (커밋하지 않고 사이트에만 배포)
    save_json(POSTS_PATH.parent / "status.json",
              {"checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    save_json(STATE_PATH, state)
    log(f"완료: 새 글/수정 {changed}건, 이번 실행 번역 {tr.chars:,}자")


if __name__ == "__main__":
    sys.exit(main())
