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


def unwrap(msg):
    """디스코드 '전달(Forward)'된 메시지면 원본 메시지 내용을 꺼냄."""
    snaps = msg.get("message_snapshots") or []
    if snaps and snaps[0].get("message"):
        return snaps[0]["message"]
    return msg


def message_text(msg):
    """본문 + 임베드를 하나의 마크다운 텍스트로."""
    msg = unwrap(msg)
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
    msg = unwrap(msg)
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


def tidy_markdown(line):
    """번역 후 어긋난 굵게(**) 표시 정리."""
    line = re.sub(r"\*{4,}", "", line)
    line = re.sub(r"\*\*\s+\*\*", " ", line)
    if line.count("**") % 2:
        line = line.replace("**", "")
    return line


def from_xml(t):
    t = re.sub(r"<x>(.*?)</x>", lambda m: "\ue002" + m.group(1) + "\ue003", t, flags=re.S)
    for tag, md in TAG_TO_MD.items():
        t = re.sub(rf"<{tag}>\s*(.*?)\s*</{tag}>", lambda m, md=md: f"{md}{m.group(1)}{md}", t, flags=re.S)
    t = re.sub(r"</?[a-z]+>", "", t)  # 혹시 남은 태그 정리
    t = html.unescape(t)
    return t.replace("\ue002", "").replace("\ue003", "")


def load_glossary_rows():
    rows = []
    if GLOSSARY_PATH.exists():
        for line in GLOSSARY_PATH.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#") or "\t" not in line:
                continue
            src, dst = line.split("\t", 1)
            if src.strip() and dst.strip():
                rows.append((src.strip(), dst.strip()))
    return rows


class QuotaExceeded(Exception):
    """이 번역기는 한도를 다 썼음 → 다음 번역기로 넘어감"""


class TryLater(Exception):
    """잠깐 막힘 (분당/일일 요청 제한) → 이번 실행은 여기까지, 다음 실행에서 이어서"""


# ---------------------------------------------------------------- DeepL
class DeepL:
    name = "deepl"

    def __init__(self, key, state):
        self.base = "https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com"
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"DeepL-Auth-Key {key}"
        self.state = state
        self.glossary_id = None
        self.chars = 0
        self.usage = None

    def check_usage(self):
        """남은 글자 수 확인. 이미 다 썼으면 False."""
        try:
            r = self.s.get(f"{self.base}/v2/usage", timeout=30)
            if r.status_code == 403:
                log("DeepL 키가 올바르지 않아서 DeepL은 건너뜁니다.")
                return False
            r.raise_for_status()
            u = r.json()
            used, limit = u.get("character_count", 0), u.get("character_limit", 0)
            self.usage = {"used": used, "limit": limit}
            log(f"DeepL 사용량: {used:,} / {limit:,}자")
            if limit and used >= limit - 200:
                log("DeepL 한도를 다 써서 다음 번역기로 넘어갑니다.")
                return False
        except requests.RequestException as ex:
            log(f"DeepL 사용량 확인 실패 ({ex}), 그대로 시도합니다.")
        return True

    def ensure_glossary(self):
        rows = load_glossary_rows()
        if not rows:
            return
        entries = "\n".join(f"{a}\t{b}" for a, b in rows)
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
            log(f"DeepL 용어집 갱신 ({len(rows)}개 항목)")
        else:
            log(f"DeepL 용어집 생성 실패, 용어집 없이 번역합니다: {r.status_code} {r.text[:200]}")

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
                raise QuotaExceeded()  # 키 문제 → 다음 번역기로
            r.raise_for_status()
            self.chars += sum(len(t) for t in texts)
            return [t["text"] for t in r.json()["translations"]]
        raise TryLater()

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
                out[i] = prefix + tidy_markdown(from_xml(res))
        return "\n".join(out)


# ---------------------------------------------------------------- Gemini
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_PROMPT = """You translate official announcements of the game "Once Human" from a Discord server into natural Korean for Korean players.

Rules:
- Output ONLY the Korean translation. No explanations, no quotes around it.
- Keep the Discord markdown and the line structure exactly: same line breaks, headings (#), lists (-), bold (**), italics (*), -# small text, > quotes.
- Tokens like ⟦0⟧, ⟦1⟧ are placeholders for links, codes, emoji and timestamps. Copy every placeholder unchanged, in a sensible position.
- Use the polite announcement style used in Korean game notices (합니다/됩니다 체).
- Keep item, weapon and event names that have no Korean entry below in English.
- Always use these official Korean terms:
{glossary}"""


class Gemini:
    name = "gemini"

    def __init__(self, key, model=None):
        self.s = requests.Session()
        self.s.headers["x-goog-api-key"] = key
        self.model = model or self.pick_model()
        self.chars = 0
        rows = load_glossary_rows()
        self.prompt = GEMINI_PROMPT.format(glossary="\n".join(f"  {a} → {b}" for a, b in rows) or "  (none)")
        log(f"Gemini 모델: {self.model}")

    def pick_model(self):
        """무료로 쓸 수 있는 가벼운 모델(Flash-Lite → Flash)을 자동으로 고름."""
        r = self.s.get(f"{GEMINI_API}/models", params={"pageSize": 200}, timeout=30)
        if r.status_code in (400, 401, 403):
            raise SystemExit(f"Gemini 키가 올바르지 않습니다 ({r.status_code}).")
        r.raise_for_status()
        names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]

        def ver(n):
            return [int(x) for x in re.findall(r"\d+", n.split("-")[1])] if "-" in n else [0]

        for want in ("flash-lite", "flash"):
            cands = [n for n in names if n.startswith("gemini-") and n.endswith(want)]
            if not cands:
                cands = [n for n in names if n.startswith("gemini-") and want in n
                         and not re.search(r"preview|exp|tts|image|live|audio", n)]
            if cands:
                return sorted(cands, key=ver)[-1]
        raise SystemExit("쓸 수 있는 Gemini 모델을 찾지 못했어요. config.json 에 gemini_model 을 직접 적어 주세요.")

    def translate_markdown(self, text):
        keep = []

        def stash(m):
            keep.append(m.group(0))
            return f"⟦{len(keep) - 1}⟧"

        masked = PROTECT_RE.sub(stash, text)
        body = {
            "systemInstruction": {"parts": [{"text": self.prompt}]},
            "contents": [{"role": "user", "parts": [{"text": masked}]}],
            "generationConfig": {"temperature": 0.2},
        }
        for attempt in range(3):
            r = self.s.post(f"{GEMINI_API}/models/{self.model}:generateContent", json=body, timeout=120)
            if r.status_code == 429:
                msg = r.text
                if "PerDay" in msg or "per day" in msg.lower():
                    log("Gemini 오늘 무료 요청 한도를 다 썼어요. 내일 이어서 번역합니다.")
                    raise TryLater()
                wait = re.search(r'"retryDelay":\s*"(\d+)', msg)
                wait = min(int(wait.group(1)) if wait else 30, 65)
                log(f"  Gemini 분당 제한, {wait}초 대기")
                time.sleep(wait + 1)
                continue
            if r.status_code >= 500:
                time.sleep(10)
                continue
            if r.status_code in (400, 401, 403):
                raise SystemExit(f"Gemini 요청 실패 ({r.status_code}): {r.text[:300]}")
            r.raise_for_status()
            cand = (r.json().get("candidates") or [{}])[0]
            out = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])).strip()
            missing = [i for i in range(len(keep)) if f"⟦{i}⟧" not in out]
            if not out or (missing and attempt < 2):
                log(f"  Gemini 결과가 불완전해서 다시 시도 (빠진 토큰 {len(missing)}개)")
                continue
            for i in missing:  # 끝까지 빠진 링크/코드는 맨 아래에 붙여서 잃지 않게
                out += f"\n{keep[i]}"
            self.chars += len(text)
            return re.sub(r"⟦(\d+)⟧", lambda m: keep[int(m.group(1))], out)
        raise TryLater()


# ---------------------------------------------------------------- chain
class Translators:
    """DeepL 먼저, 한도가 끝나면 Gemini."""

    def __init__(self, state, config):
        self.engines = []
        self.deepl = None
        dk = os.environ.get("DEEPL_API_KEY", "").strip()
        gk = os.environ.get("GEMINI_API_KEY", "").strip()
        if dk:
            d = DeepL(dk, state)
            self.deepl = d
            if d.check_usage():
                d.ensure_glossary()
                self.engines.append(d)
        self._gemini_key = gk
        self._gemini_model = config.get("gemini_model") or None
        if not dk and not gk:
            raise SystemExit("DEEPL_API_KEY 또는 GEMINI_API_KEY 중 하나는 설정해야 해요.")

    def _add_gemini(self):
        if self._gemini_key and not any(e.name == "gemini" for e in self.engines):
            self.engines.append(Gemini(self._gemini_key, self._gemini_model))
            return True
        return False

    def translate(self, text):
        while True:
            if not self.engines and not self._add_gemini():
                raise TryLater()
            eng = self.engines[0]
            try:
                return eng.translate_markdown(text), eng.name
            except QuotaExceeded:
                log(f"{eng.name} 한도 소진 → 다음 번역기로")
                self.engines.pop(0)

    def summary(self):
        return {"deepl": self.deepl.usage if self.deepl else None,
                "gemini": bool(self._gemini_key)}


# ---------------------------------------------------------------- main
def main():
    config = load_json(CONFIG_PATH, None)
    if not config or not config.get("channels"):
        raise SystemExit("config.json 에 channels 를 설정하세요.")
    channels = [c for c in config["channels"] if str(c.get("id", "")).isdigit()]
    if not channels:
        raise SystemExit("config.json 의 채널 ID가 비어 있습니다 (숫자 ID를 넣어 주세요).")

    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN 이 설정되지 않았습니다.")

    state = load_json(STATE_PATH, {})
    posts = {p["id"]: p for p in load_json(POSTS_PATH, {"posts": []})["posts"]}
    discord = Discord(token)
    tr = Translators(state, config)

    fetch_limit = int(config.get("fetch_limit", 30))
    changed = pending = 0
    stop = False
    for ch in channels:
        if stop:
            break
        cid = str(ch["id"])
        info = discord.get(f"/channels/{cid}")
        guild = info.get("guild_id", "@me")
        log(f"#{info.get('name', cid)} ({ch.get('category', '')}) 확인 중")
        msgs = discord.get(f"/channels/{cid}/messages", limit=min(fetch_limit, 100))
        empty = sum(1 for m in msgs if not message_text(m) and not message_images(m))
        log(f"  메시지 {len(msgs)}개 (내용을 읽을 수 없는 것 {empty}개)")
        if msgs and empty == len(msgs):
            log("  ⚠ 메시지 내용이 전부 비어 있어요. 개발자 포털 Bot 메뉴에서 MESSAGE CONTENT INTENT 를 켜 주세요.")
        for msg in reversed(msgs):  # 오래된 것부터
            if msg.get("type") not in (0, 19, 20):
                log(f"  건너뜀(시스템 메시지 type={msg.get('type')}): {msg['id']} {message_text(msg)[:40]!r}")
                continue
            text = message_text(msg)
            images = message_images(msg)
            if not text and not images:
                continue
            old = posts.get(msg["id"])
            orig = unwrap(msg)
            edited = msg.get("edited_timestamp")
            if old and old.get("edited") == edited and old.get("source") == text:
                continue
            if stop:
                pending += 1
                continue
            log(f"  번역: {msg['id']} {text[:50]!r}")
            try:
                ko, engine = tr.translate(text) if text else ("", None)
            except TryLater:
                log("  번역기가 잠시 막혀서 나머지는 다음 실행에서 이어갑니다.")
                stop = True
                pending += 1
                continue
            author = msg.get("author", {})
            posts[msg["id"]] = {
                "id": msg["id"],
                "category": ch.get("category", "공지"),
                "channel": info.get("name", ""),
                "author": author.get("global_name") or author.get("username", ""),
                "forwarded": orig is not msg,
                "timestamp": orig.get("timestamp") or msg["timestamp"],
                "edited": edited,
                "source": text,
                "ko": ko,
                "engine": engine,
                "images": [download_image(u, msg["id"], n) for n, u in enumerate(images)],
                "link": f"https://discord.com/channels/{guild}/{cid}/{msg['id']}",
            }
            changed += 1

    keep = int(config.get("keep", 500))
    ordered = sorted(posts.values(), key=lambda p: p["timestamp"], reverse=True)[:keep]
    save_json(POSTS_PATH, {"posts": ordered})
    save_json(POSTS_PATH.parent / "status.json", {
        "checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "pending": pending,
        **tr.summary(),
    })
    save_json(STATE_PATH, state)
    used = ", ".join(f"{e.name} {e.chars:,}자" for e in tr.engines) or "없음"
    log(f"완료: 새 글/수정 {changed}건, 대기 {pending}건, 번역량: {used}")


if __name__ == "__main__":
    sys.exit(main())
