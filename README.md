# 자이스토리 문제 분할 캡처 (Beta)

스캔 PDF 교재에서 문제를 자동으로 잘라 저장하는 GUI 프로그램.  
자이스토리 공통수학 시리즈를 기준으로 설계되었으나, 단원 prefix와 범위를 바꾸면 다른 단원에도 적용할 수 있다.

---

## 필요한 외부 프로그램 (반드시 설치)

### 1. Tesseract OCR
- 다운로드: https://github.com/UB-Mannheim/tesseract/wiki
- 설치 경로: `C:\Program Files\Tesseract-OCR\tesseract.exe` (기본값 사용 권장)
- Language data: 설치 시 **English** 체크 (숫자 OCR에만 사용)

### 2. Poppler (pdftoppm)
- 다운로드: https://github.com/oschwartz10612/poppler-windows/releases
- 압축 해제 후 `bin` 폴더를 다음 경로 중 하나에 놓는다:
  - `C:\Program Files\poppler\bin\`
  - `C:\poppler\bin\`
  - `C:\tools\poppler\bin\`
- 또는 시스템 PATH에 `bin` 폴더를 추가한다.

---

## Python 패키지 설치

```bash
pip install -r requirements.txt
```

필요 패키지: `opencv-python`, `numpy`, `pytesseract`  
tkinter는 Python 표준 라이브러리에 포함되어 있다.

---

## 실행 방법

```bash
python problem_segmenter_gui.py
```

---

## GUI 입력값 설명

| 항목 | 설명 | 예시 |
|------|------|------|
| 원본 PDF | 교재 스캔 PDF 파일 | `자이스토리_공통수학1.pdf` |
| 출력 폴더 | 결과 저장 폴더 | `./problem_db_output` |
| 교재명 | 메타데이터에 기록되는 이름 | `자이스토리 공통수학1` |
| 단원 Prefix | 파일명 앞에 붙는 단원 코드 | `A`, `B`, `C` |
| 페이지 범위 | PDF에서 처리할 페이지 (시작 ~ 끝) | `13 ~ 32` |
| 문제번호 범위 | 예상 문제 번호 (시작 ~ 끝) | `39 ~ 158` |
| 해상도 DPI | 렌더링 품질. 기본 300 권장 | `200 / 300 / 400` |
| 흰 여백 제거 | crop 후 바깥 흰 여백을 약하게 제거 | 기본 켜짐 |

### 예상 문제 수 계산

끝 번호 − 시작 번호 + 1 = 예상 개수  
실제 탐지 개수와 비교해 경고를 표시한다.

---

## 결과 폴더 구조

```
출력폴더/
  images/
    A039.png      ← 문제 이미지 (zero-padding)
    A040.png
    ...
  debug/
    page_013.png  ← 원본 페이지 + crop 박스 오버레이
    page_014.png
    ...
  db.json         ← 전체 메타데이터
  review.html     ← 브라우저 검수 뷰어
```

### db.json 구조

```json
{
  "textbook": "자이스토리 공통수학1",
  "prefix": "A",
  "start": 39,
  "end": 158,
  "count": 120,
  "expected_count": 120,
  "last_id": "A158",
  "ocr_agreement": "115/120",
  "problems": [
    {
      "id": "A39",
      "page": 13,
      "column": "L",
      "bbox": [120, 200, 560, 480],
      "image": "images/A039.png",
      "ocr_raw": 39,
      "ocr_mismatch": false
    }
  ],
  "warnings": []
}
```

---

## exe 파일 만들기

```bash
pip install pyinstaller
pyinstaller --onefile --windowed problem_segmenter_gui.py
```

빌드 후 `dist/problem_segmenter_gui.exe` 파일이 생성된다.

**주의**: Tesseract와 Poppler는 exe에 자동 포함되지 않는다.  
exe를 다른 PC에서 실행할 때도 위 두 프로그램을 별도로 설치해야 한다.

---

## 동작 원리

1. `pdftoppm`으로 PDF 페이지를 PNG로 렌더링
2. OpenCV HSV 필터로 매젠타색 단원 글자(문제 헤더)를 탐지
3. 크기/채움비/열 위치 필터로 가짜 뱃지 제거
4. 왼쪽 열(위→아래) → 오른쪽 열(위→아래) 순서로 정렬
5. 시작 번호부터 연속 번호 부여 (OCR 미사용)
6. Tesseract로 OCR 숫자를 읽어 배정 번호와 비교 (검수용 경고만)
7. 문제별 PNG 저장 + db.json + review.html + debug overlay 저장

---

## 다른 단원 적용 예시

| 단원 | Prefix | 시작번호 | 끝번호 | 시작페이지 | 끝페이지 |
|------|--------|----------|--------|------------|----------|
| A단원 | A | 39 | 158 | 13 | 32 |
| B단원 | B | 1 | 120 | 33 | 55 |
| C단원 | C | 1 | 100 | 56 | 74 |

페이지 범위와 문제 번호는 교재마다 다르므로 직접 확인 후 입력한다.
