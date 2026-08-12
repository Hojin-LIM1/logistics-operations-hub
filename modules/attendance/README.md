# LogisticsOfficeAutomation Python v3

Python v3는 기존 TypeScript v2를 대체하지 않는 별도 처리 엔진입니다.
검수 완료된 OCR JSON, CAPS 원본, 월별 출근부 누적본, 월별 CAPS 누적본을 받아
두 누적 엑셀과 검증 리포트를 생성합니다.

## 현재 범위

- 검수 완료 OCR JSON의 Pydantic 검증
- CAPS `.xlsx` 및 `.xls` 읽기
- 이름·시간·익일 표기 정규화
- 동일인 CAPS 최초 출근·최종 퇴근 집계
- 수기 명단 우선, CAPS 시간 우선 정책
- CAPS 전용 인원의 최종 명단 제외 및 검증 기록
- 기존 누적 엑셀 복제 후 신규 날짜 시트 생성
- CAPS 참조 시트와 검증 리포트 생성
- 원본 파일 비덮어쓰기와 버전 파일명 생성
- 선택형 Tesseract OCR 후보 JSON 생성
- CLI와 현장 작업자용 Tkinter 화면

사진 OCR 결과는 바로 최종 엑셀에 반영하지 않습니다. 먼저 후보 JSON을 만들고 사람이
이름과 시간을 검수한 뒤 모든 작업자의 `review_required`를 `false`로 바꿔야 합니다.

## 설치

```powershell
PowerShell -ExecutionPolicy Bypass -File .\install_v3.ps1
```

설치 스크립트는 Python 3.12를 우선 사용하고, 없으면 3.11을 사용합니다. OCR 기능에
필요한 Tesseract 프로그램 또는 한국어 학습 데이터가 없으면 설치 완료 전에 경고합니다.

## CLI 실행

```powershell
.\.venv\Scripts\logistics-v3.exe process `
  --manual-json ".\examples\reviewed_ocr.json" `
  --caps "C:\업무\20260722.xls" `
  --attendance-target "C:\업무\7월(0720).xlsx" `
  --caps-target "C:\업무\26년7월 캡스(0720).xlsx" `
  --output-dir ".\outputs"
```

## 현장 화면 실행

```powershell
.\run_v3.ps1
```

실행 화면에서 검수 JSON과 세 엑셀 파일, 결과 폴더를 선택하면 됩니다.

## 개인정보 없는 데모

```powershell
.\.venv\Scripts\logistics-v3.exe demo --output-dir ".\demo"
```

`demo-inputs`와 `demo-results`가 생성되며, 실제 업무 파일 없이 전체 처리 결과를 확인할
수 있습니다.

## OCR 후보 JSON

Tesseract와 한국어 학습 데이터가 설치되어 있을 때 다음 명령으로 후보 JSON을 만들 수
있습니다.

```powershell
.\.venv\Scripts\logistics-v3.exe ocr `
  --image "C:\업무\수기출근부.jpg" `
  --output ".\outputs\OCR_후보.json"
```

OCR 후보는 반드시 사람이 검수해야 합니다. Google/NAVER OCR은 v2의 인증된 보안
프록시를 계속 사용하며, Python v3에서 API 키를 로컬 실행 파일에 넣지 않습니다.

## 테스트

외부 서비스 없이 실행되는 표준 테스트:

```powershell
$env:PYTHONPATH="$PWD\src"
python -m unittest discover -s tests -v
```

현재 기준은 총 36개이며 모두 일반 통과 테스트입니다. 기존에 미수정 결함을 고정하던
`expectedFailure` 11개는 리팩터링 후 일반 회귀 테스트로 전환했습니다.

- `test_regression_policy.py`: 검수 스키마, 시간, CAPS 시트 선택, OCR 행 파싱
- `test_ocr_image_safety.py`: 날짜 인식과 EXIF 방향 보정
- `test_excel_safety_regressions.py`: 병합 셀, 이미지, 구역 배치, 결과 공개 원자성
- `test_security.py`: 매크로, 외부 연결, 경로 순회, 비정상 OOXML

수정 내역과 아직 필요한 운영 환경 검증은
[`UNRESOLVED_DEFECTS.md`](UNRESOLVED_DEFECTS.md)를 참조해 주세요. GitHub Actions에서도
Python 3.11/3.12별 unittest, Ruff, Mypy 검사를 수행합니다.

## 안전 원칙

- 입력 원본을 수정하거나 덮어쓰지 않습니다.
- 같은 출력 파일이 있으면 `_v2`, `_v3` 이름으로 저장합니다.
- CAPS 파일명 날짜의 전일과 OCR 근무일자가 다르면 중단합니다.
- 동명이인 또는 중복 수기 이름은 자동 병합하지 않고 중단합니다.
- 해석할 수 없는 CAPS 시간은 누락으로 간주하지 않고 중단합니다.
- 매크로·ActiveX·OLE 개체·외부 연결이 포함된 OOXML은 안전하게 중단합니다.
- 로그에는 작업자별 전체 출퇴근 기록을 남기지 않습니다.

## 현재 제한

- 복잡한 도형이나 매크로가 있는 엑셀은 형식 손상을 막기 위해 처리하지 않습니다.
- Python에서 Google/NAVER OCR을 직접 호출하지 않습니다.
- 새로운 현장 양식은 개인정보를 제거한 골든 파일 UAT 후 레이아웃 어댑터를 추가해야 합니다.
- `.xls` 입력에는 `xlrd`가 필요합니다.
- Tesseract OCR을 쓰려면 별도 프로그램과 한국어 학습 데이터가 설치되어 있어야 합니다.
