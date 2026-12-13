# 맛집 유튜브 자동편집 (matjip)

오즈모 포켓 4·아이폰으로 찍은 맛집 영상을 폴더에 넣으면 장면 분석 → 내레이션 대본 → 녹음 정리·자막 → 컷 배치 → 쇼츠·썸네일·제목까지 자동으로 만드는 파이프라인입니다. 전체 계획은 계획 문서를 참고하세요.

지금은 **2단계(가져오기와 장면 분석)**까지 구현돼 있습니다.


## 원칙

- **촬영 원본 화질을 떨어뜨리지 않는다.** 원본 파일은 읽기만 하고, 완성본·썸네일은 항상 원본에서 바로 만든다 (4K 원본 → 4K, 60fps 원본 → 59.94fps). 자세한 내용은 [CLAUDE.md](CLAUDE.md).
- 화면 위쪽 강조 자막은 넣지 않는다.
- 폴더 이름은 `YYYYMMDD_0001_상호`.

## 윈도우 설치 가이드

PowerShell을 열고 순서대로 실행하세요.

### 1. 기본 도구 설치

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
winget install -e --id Git.Git
winget install -e --id Microsoft.VCRedist.2015+.x64
```

마지막 줄은 Visual C++ 런타임 업데이트입니다. 런타임이 오래되면 Whisper 모델을 불러올 때 프로그램이 멈출 수 있습니다(관리자 권한 창이 한 번 뜹니다).

설치 후 **PowerShell을 닫았다가 다시 열어야** PATH가 반영됩니다. 확인:

```powershell
python --version   # 3.12.x
ffmpeg -version    # 첫 줄에 버전이 나오면 OK
```

### 2. 코드 받기와 가상환경

```powershell
cd ~\Documents
git clone https://github.com/soyeinki/matjip-autoedit.git
cd matjip-autoedit
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

`Activate.ps1` 실행이 막히면 한 번만 아래를 실행하세요.

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

### 3. Claude API 연결

둘 중 하나를 고르세요.

- **브라우저 로그인(권장)**: Anthropic CLI(`ant`)를 설치한 뒤 `ant auth login` 을 실행하면 키 없이 연결됩니다. 이 계정은 claude.ai 계정과 별개인 Claude Console 계정입니다.
- **API 키**: [Claude Console](https://platform.claude.com)에서 키를 만들고, `.env.example` 을 `.env` 로 복사해 `ANTHROPIC_API_KEY=` 뒤에 붙여 넣습니다.

```powershell
copy .env.example .env
notepad .env
```

`.env` 는 `.gitignore` 에 들어 있어 GitHub에 올라가지 않습니다.

### 4. 점검

```powershell
matjip doctor
```

처음 실행하면 Whisper 모델(수십 MB)을 내려받느라 1~2분 걸립니다. 네 항목이 모두 `[OK]` 면 1단계 완료입니다.

### 5. 촬영본 확인

오즈모 SD카드와 아이폰(USB 또는 iCloud 사진)에서 영상을 한 폴더에 모은 뒤:

```powershell
matjip probe "D:\맛집\2026-12-10_가게이름"
```

기기, 해상도, fps, 길이, HDR 여부가 나옵니다. 두 기기의 fps가 다르거나 아이폰이 HDR이면 2단계에서 자동으로 맞춥니다.

## 이 노트북(X1 카본) 기준 메모

- NVIDIA 그래픽카드가 없어 Whisper는 CPU로 돌립니다. 기본값 `medium` 모델 기준 내레이션 10분 분량에 몇 분 정도 걸릴 것으로 예상하며, 실제 속도는 첫 영상으로 확인합니다. 너무 느리면 `.env` 에서 `MATJIP_WHISPER_MODEL=small` 로 바꾸세요.
- 촬영 원본과 작업 파일(`work/`)은 저장소에 올리지 않습니다.

## 명령 요약

| 명령 | 하는 일 |
| --- | --- |
| `matjip doctor` | 파이썬, ffmpeg, Whisper, Claude API 연결 점검 |
| `matjip new --store <상호> [--area <지역>]` | `촬영원본` 바로 아래 새 영상·녹음을 `촬영원본\YYYYMMDD_0001_상호\` 로 옮기고 같은 이름의 작업 폴더를 만듦. 이후 명령은 번호만 써도 됨 (`matjip ingest 2`) |
| `matjip list` | 지금까지 영상 목록과 진행 단계 |
| `matjip probe <폴더>` | 폴더 안 클립의 기기·해상도·fps·길이·회전·비트·HDR 표시 |
| `matjip ingest <폴더> --name <작업이름>` | 클립을 촬영 순서로 정렬하고 1920x1080·29.97fps·H.264로 통일. 세로 영상은 기본으로 제외(`--include-vertical` 로 포함하면 흐린 배경을 깐 가로 화면으로 변환), HDR은 SDR로 변환 |
| `matjip script <작업이름>` | `work/<작업이름>/memo.md` 의 맛 메모와 장면 목록으로 녹음용 대본(`script.md`) 생성 |
| `matjip voice <작업이름> <녹음파일> [--part shorts]` | 녹음을 받아 적어 대본 문장별로 자르고(다시 읽은 문장은 마지막 것 사용) 음량을 맞춤. 결과는 `lines\` 와 `voice_<part>.json` |
| `matjip render <작업이름> [--part shorts] [--res auto\|4k\|1080]` | 클립·녹음·자막을 합쳐 `out\longform.mp4`(원본이 4K면 원본에서 바로 4K, 60fps 원본이면 59.94fps) 또는 `out\shorts.mp4`(가로 영상을 비율 그대로 세로 화면 가운데에, 뒤는 흐린 배경. 4K 원본이면 2160x3840)를 만듦. 현장음은 작게 깔고 내레이션을 얹음. 글꼴은 `.env` 의 `MATJIP_FONT`(기본 맑은 고딕) |
| `matjip style [작업이름]` | 운영자가 대본과 다르게 읽은 부분으로 배운 말투 보기 / 다시 학습. 녹음을 정리할 때마다 자동으로 학습되고(`work\_말투\말투.md`), 다음 대본부터 그 말투로 씀 |
| `matjip thumbnail <작업이름> [--rerender]` | 베스트 장면 프레임을 Claude가 보고 썸네일 후보 3개(장면+문구+제목 예시)를 골라 `out\thumbs\thumb_N.jpg`(1280x720)와 모아보기 `thumbs_all.jpg` 생성. 문구를 바꾸려면 `thumbs.json` 을 고치고 `--rerender` |
| `matjip analyze <작업이름>` | 클립마다 대표 프레임을 Claude에게 보내 장면 목록(`work/<작업이름>/scenes.md`) 생성 |

## 2단계 사용 예

```powershell
matjip ingest "D:\클로드\촬영원본" --name 2026-07-05_가게이름
matjip analyze 2026-07-05_가게이름
```

결과는 `work\2026-07-05_가게이름\` 에 생깁니다.

- `clips\` : 통일된 클립 (번호는 촬영 순서)
- `manifest.json` : 원본과 변환 정보
- `scenes.json`, `scenes.md` : 장면 목록 (구간, 장면 종류, 설명, 상태, 하이라이트 점수, 등장 음식)

인텔 내장 그래픽(QSV)이 있으면 디코딩과 인코딩에 자동으로 쓰고, 안 되면 CPU로 돌아갑니다. `.env` 의 `MATJIP_HWACCEL` 로 바꿀 수 있습니다(`auto` 기본, `qsv-decode` 는 디코딩만, `none` 은 CPU만). analyze는 앞 클립의 흐름을 참고해 각 클립을 분석한 뒤, 마지막에 음식 목록 정리, 전체 기준 베스트 장면, 겹치는 클립, 얼굴이 보이는 클립을 한 번에 정리합니다.

180도 회전 표시가 붙은 클립은 Claude가 표시를 따른 화면과 무시한 화면을 비교해 실제로 똑바른 쪽을 고릅니다(오즈모로 내려다보며 찍으면 표시가 잘못 붙는 경우가 있음). 직접 정하려면 `work\<작업이름>\rotation.json` 에 `{"파일이름": "ignore"}` 또는 `"flag"` 를 적으세요.

두 명령 모두 이미 끝난 클립은 건너뛰므로 중간에 끊겨도 다시 실행하면 이어서 합니다. 처음부터 다시 하려면 `--force` 를 붙이세요. 분석 비용은 클립 12개(3분) 기준 수백 원 수준으로 예상합니다.
