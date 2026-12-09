# 원스휴먼 공지 번역 게시판

원스휴먼 공식 디스코드의 **업데이트 / 이벤트 공지**를 30분마다 가져와서 한국어로 번역하고, 게시판 형태의 웹페이지로 보여줍니다.

```
공식 서버 공지 채널 ──팔로우──▶ 내 서버 채널 ──봇이 읽음──▶ DeepL 번역 ──▶ GitHub Pages 사이트
```

- 서버 비용 없음 (GitHub Actions + GitHub Pages 무료)
- 번역: DeepL 먼저 쓰고, DeepL 무료 크레딧(1회성 100만 자)이 끝나면 자동으로 Gemini 무료 API로 넘어가요.
- 게임 용어는 `glossary.tsv`에 적힌 한국 공식 표기로 통일 (감염물, 메타, 날코트 등)
- 리딤 코드는 자동으로 강조되고, 클릭하면 복사돼요.
- 원문 보기, 디스코드 원본 링크, 분류 탭, 검색 지원

---

## 설정 순서 (처음 한 번, 20~30분)

### 1. 내 디스코드 서버에 채널 만들기
내 서버가 없으면 디스코드 왼쪽 `+` → "직접 만들기"로 하나 만드세요. 그 안에 채널 두 개를 만듭니다.
- `#원스휴먼-업데이트`
- `#원스휴먼-이벤트`

### 2. 공식 서버 공지 채널 팔로우
원스휴먼 공식 서버에서 업데이트 공지 채널로 가서, 채널 상단(또는 메시지 입력창 자리)의 **팔로우** 버튼을 누르고 → 내 서버 → `#원스휴먼-업데이트` 선택.
이벤트 공지 채널도 똑같이 `#원스휴먼-이벤트`로 팔로우하세요.

> 팔로우 버튼은 "공지 채널"에만 있어요. 이후 새 공지가 올라오면 내 채널에 자동으로 복사됩니다. (이미 올라와 있던 예전 글은 복사되지 않아요.)

### 3. 디스코드 봇 만들기
1. https://discord.com/developers/applications 접속 → **New Application** → 이름 입력 (예: 원스휴먼 번역)
2. 왼쪽 **Bot** 메뉴
   - **Reset Token** → 나온 토큰을 복사해서 잠깐 메모장에 (이게 `DISCORD_BOT_TOKEN`, 절대 남에게 보여주지 마세요)
   - 아래 **Privileged Gateway Intents**에서 **MESSAGE CONTENT INTENT** 켜고 저장
3. 왼쪽 **OAuth2** → **URL Generator**
   - Scopes: `bot`
   - Bot Permissions: `View Channels`, `Read Message History`
   - 맨 아래 생성된 URL을 브라우저로 열어서 내 서버에 초대

### 4. 채널 ID 복사
디스코드 **사용자 설정 → 고급 → 개발자 모드** 켜기 → 1번에서 만든 채널을 우클릭 → **채널 ID 복사**.
두 채널 모두 ID를 메모해 두세요.

### 5. 번역 API 키 발급
**DeepL** (Developer 플랜: 무료, 1회성 100만 자, 다시 채워지지 않음)
1. https://www.deepl.com/pro-api 에서 Developer 플랜 가입
2. 계정 → **API 키** 탭에서 키 복사 (이게 `DEEPL_API_KEY`)

**Gemini** (무료, 카드 필요 없음, 하루 요청 수 제한 있음)
1. https://aistudio.google.com/apikey 에 구글 계정으로 접속
2. **API 키 만들기** → 키 복사 (이게 `GEMINI_API_KEY`)
3. 무료 버전은 보낸 내용이 구글 서비스 개선에 쓰일 수 있어요. 공개된 공지만 보내니까 문제 되지 않아요.

둘 중 하나만 있어도 작동해요. 둘 다 넣으면 DeepL → Gemini 순서로 써요.

### 6. GitHub 저장소 만들기
1. GitHub에서 **New repository** → 이름 예: `oncehuman-news` → **Public** 선택
   > 무료 계정에서 GitHub Pages를 쓰려면 공개 저장소여야 해요. 저장소에 올라가는 건 공개 공지의 번역뿐이고, 봇 토큰과 API 키는 아래 Secrets에 따로 저장돼서 공개되지 않아요. 사이트는 검색엔진에 노출되지 않도록 설정해 뒀어요.
2. 이 폴더의 파일을 전부 업로드
   - 웹에서 올릴 때 주의: `.github` 폴더는 맥에서 숨김 폴더라 안 보일 수 있어요. 안 올라갔다면 **Add file → Create new file**에서 파일 이름을 `.github/workflows/update.yml`로 쓰고 내용을 붙여넣으세요.

### 7. 토큰과 키 등록
> 6번에서 파일을 올리자마자 Actions에 빨간 X(실패)가 하나 생길 수 있어요. 아직 키를 안 넣어서 그런 거라 무시하면 돼요.

저장소 **Settings → Secrets and variables → Actions → New repository secret**에서 두 개 등록:
| Name | Secret |
|---|---|
| `DISCORD_BOT_TOKEN` | 3번의 봇 토큰 |
| `DEEPL_API_KEY` | 5번의 DeepL 키 |
| `GEMINI_API_KEY` | 5번의 Gemini 키 |

### 8. 사이트 켜기
**Settings → Pages → Build and deployment → Source**를 **GitHub Actions**로 변경.

### 9. 채널 ID 입력 (= 첫 실행)
저장소에서 `config.json`을 열고 연필(수정) 버튼 → 4번에서 복사한 ID로 바꾸고 **Commit changes**.
```json
{ "id": "1234567890123456789", "category": "업데이트" },
{ "id": "9876543210987654321", "category": "이벤트" }
```
저장하면 자동으로 첫 실행이 시작돼요.

### 10. 확인
**Actions** 탭에서 **공지 번역 업데이트**에 초록 체크가 뜨면 완료. (수동 실행은 같은 화면의 **Run workflow** 버튼)
사이트 주소: `https://<내 GitHub 아이디>.github.io/<저장소 이름>/`

이후로는 30분마다 자동으로 확인해요. 사이트를 열어 두면 5분마다 새 글을 다시 불러옵니다.

---

## 자주 겪는 문제

| 증상 | 해결 |
|---|---|
| Actions 실행이 빨간 X, "디스코드 접근 거부 (403)" | 봇이 서버에 초대됐는지, 그 채널을 볼 권한이 있는지 확인 |
| "(401)" | 봇 토큰이 틀렸어요. Reset Token 후 Secret 다시 등록 |
| 글은 오는데 내용이 비어 있음 | 3번의 MESSAGE CONTENT INTENT가 꺼져 있어요 |
| "DeepL 키가 올바르지 않아서 DeepL은 건너뜁니다" | Secret의 `DEEPL_API_KEY` 확인 |
| "Gemini 키가 올바르지 않습니다" | Secret의 `GEMINI_API_KEY` 확인 |
| 게시판이 비어 있음 | 팔로우 이후에 올라온 공지부터 쌓여요. 첫 공지가 올 때까지 기다려 주세요 |
| 사이트 위에 "번역 대기 N건" | Gemini 무료 하루 한도에 걸린 거예요. 다음 날 자동으로 이어서 번역돼요 |
| 오랫동안 자동 실행이 멈춤 | GitHub는 60일간 활동 없는 저장소의 예약 실행을 멈춰요. Actions 탭에서 다시 켜면 돼요 |

## 예전 공지를 지금 바로 가져오기
팔로우는 앞으로 올라오는 공지만 복사해 줘요. 이미 올라와 있는 공지가 보고 싶으면:
1. 공식 서버의 공지 메시지에 마우스를 올리고 → **⋯ (더 보기)** → **전달(Forward)**
2. 내 서버의 `#원스휴먼-업데이트` 또는 `#원스휴먼-이벤트` 선택 → 보내기
3. 저장소 **Actions → 공지 번역 업데이트 → Run workflow** 를 누르면 1~2분 안에 사이트에 올라와요 (기다리면 30분 안에 자동으로도 올라와요)

전달한 글은 원래 공지 날짜로 표시돼요. 채널별 최근 30개까지 확인해요.

## 고쳐 쓰기
- **용어 번역 바꾸기**: `glossary.tsv`에 `영어<탭>한국어` 줄 추가/수정
- **확인 주기**: `.github/workflows/update.yml`의 `*/30` (분 단위, 최소 5)
- **Gemini 모델 고정**: 자동으로 무료 Flash-Lite 모델을 골라요. 바꾸고 싶으면 `config.json`에 `"gemini_model": "모델이름"` 추가
- **분류 추가**: `config.json`에 채널을 더 넣고 `category`에 원하는 이름
