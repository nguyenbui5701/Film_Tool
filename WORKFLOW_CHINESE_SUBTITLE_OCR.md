# Phim co hai hang sub: doc rieng sub Trung bang Paddle

Pipeline nay nam trong FilmDubLab. Khong sua code/batch/venv meme va khong
ghi de job ASR cu. Chi doc sub Trung trong ROI duoc chi dinh, khong doc nhan
ten doc hoac sub Nhat o ngoai ROI. Tu Han co the thuoc ca hai ngon ngu: loc
kana chi la lop phu, KHONG thay the viec chon dung hang sub.

## 1. Chon video va vung sub

Voi job `film_new` da co, video nguon la `jobs/vd1/vd1.mp4` (1920x1080).
Da xem cac frame dai dien; ROI thu la `160 868 1600 90` (x y width height),
chi gom hang Trung. Khong sao chep ROI nay cho video khac khi chua xem hinh.
Hai file kiem tra: `jobs/film_new/ocr-source-contact-detail.jpg` va
`jobs/film_new/chinese-roi-check.png`.

Chay probe 45 giay dau (co ca doan co hai ngon ngu):

```powershell
cd D:\Vibecode\FilmDubLab
.\run_film_ocr.cmd probe --job film_new --roi 160 868 1600 90 --seconds 45
```

Moi lan chay tao folder `jobs/film_new/ocr-probe-*` rieng. Xem:
- `chinese-roi.mkv`: crop lossless dua cho Paddle, khong sua video goc.
- `paddle.timeline.json`: ket qua canonical tren crop.
- `dialogue.candidates.json`: cau Trung, timing va bbox da quy ve video goc.
- `ocr-review.json`: chu bi loai, ASR chua co OCR, cac caption overlap.
- `manifest.json`: hash nguon, ROI va hash script Paddle de truy vet.

Luu tru: crop dung FFV1 lossless compact (khong doi pixel/FPS/ROI). Probe van
giu `chinese-roi.mkv` de xem. Voi full run/import, sau khi tao job THANH CONG,
mac dinh xoa RIENG crop tam; giu raw OCR, candidates, review va manifest.
`--keep-crop-video` giu lai crop; `--crop-storage legacy` dung codec options cu.
Lan chay loi/bi dung giu crop de debug. OCR full van can dung luong tam lon
trong luc chay; cleanup sau thanh cong khong lam giam dinh dung luong do.
Khong xoa crop cua process dang chay. Import JSON full khong can file crop.

Probe khong tao job moi va khong sua transcript/take/project cu. Neu hang sub
Trung doi vi tri, bi hai dong, hoac Nhat lot vao crop, can doi ROI/review truoc
khi chay full. Kana trong OCR se bi loai va liet ke, khong cat bo mot phan cau
roi tu cho rang phan con lai la tieng Trung.

## 2. Chay full vao job moi

Sau khi probe dat:

```powershell
.\run_film_ocr.cmd run --job film_new --new-job film_new_ocr --roi 160 868 1600 90
```

Job moi dung OCR lam sourceText va thoi gian hien subtitle lam khung doc.
Khong lay moi OCR lam mot nguoi noi: toan bo van `narrator` / Truc Ly.
ASR cu duoc luu trong `asr.reference.json`, doi chieu qua `asr_references`.
Mac dinh KHONG them cau ASR thieu sub Trung vao loi long tieng; xem danh sach
`asr_unmatched`/`asr_partial_coverage` trong `ocr-review.json` de tranh bo sot
ma khong biet. Day khong phai xac nhan audio o do khong co loi noi.

Cac OCR ID trung noi dung, bbox overlap va gap toi da 2 frame duoc noi; cac
cau khac noi dung bi overlap se dung tao job, yeu cau xem ket qua thay vi xoa
mot cau. Khong tu sua timing cac cau de lam render chay qua.

Adapter phim cung noi cac bien the chi khac dau cau (giu dau cau da nhan
duoc). Cac manh cung hang/cung khoang frame chi duoc ghep trai-sang-phai
khi co mot detection day du ngay gan do xac nhan noi dung va bbox tong.
Khong tu ghep hai cau khac noi dung, khac hang hoac khac so lieu. Moi sua
doi nay co dau vet trong `caption_repairs`; raw Paddle van giu nguyen.
Voi probe, ASR chi duoc danh gia trong khoang video da quet, khong bao thieu
cho phan video chua chay OCR.

Background cu duoc copy sang job moi neu hash con dung; giu ket qua nghe
duyet da co cho cung video, khong can tach Demucs lai. Khong copy ban dich,
take, cast approval hay render cu. Phai dich lai theo ID cua job OCR moi.

Video moi chua co job: chay `run.cmd init --job <ten> <video>` truoc. ASR la
tuy chon de doi chieu (chay transcribe neu can); OCR khong phu thuoc ban ASR.
Neu chua co ASR thi bao cao khong the liet ke cac loi noi bi OCR bo sot.

Neu OCR full da chay xong nhung can xu ly lai buoc chuyen doi/tao job, khong
can chay Paddle lai: dung `run_film_ocr.cmd import --job film_new --new-job
film_new_ocr --roi 160 868 1600 90 --audit-dir "<folder ocr-run-...>"`.
Lenh import kiem tra source/ROI/frame count va tu choi audit probe.

## 3. Dich, doc, render

Kiem tra `jobs/film_new_ocr/dialogue.json` va `ocr-review.json`, sau do:

```powershell
$Job = 'film_new_ocr'
$JobDir = "D:\Vibecode\FilmDubLab\jobs\$Job"
.\run_film_translation.cmd export --job $Job --output "$JobDir\translation-request.json"
```

Gui request va `Prompt_film_translation_v1.txt` moi cho ChatGPT. Khong tai su
dung ban dich ASR cu theo ID. Import, approve-audition, generate, review nen,
render va prepare_capcut_film theo `WORKFLOW_CHATGPT_CAPCUT.md`.

OCR khong phai forced alignment: text hien tren hinh co the som/muon hon audio.
OCR cung co the doc sai va bo sot chu; can duyet probe. Khung subtitle day du
co the giam ASR chia vun, nhung KHONG dam bao WAV tieng Viet se vua thoi gian.
Van can kiem tra timing, adaptive tempo va nghe preview nhu hien tai.

## 4. Vi tri trong CapCut

`capcut-input.json` giu bbox OCR trong `source_rect`/`rect` va
`position_source="ocr"`. Canvas 9:16 va style template van duoc giu nguyen.

- Mac dinh builder/batch: `--subtitle-placement template`, vi tri sub nhu cu.
- Them `--subtitle-placement ocr` vao lenh `build_film_capcut_project.py` de
  dat tam sub theo bbox Trung, quy doi qua video aspect-fit trong canvas 9:16.
  Chi doi vi tri, khong doi font/size/mau/background va khong tao o cover den.

Phien ban nay lay bbox static cho subtitle phim; khong animate bang bbox
keyframes cua meme. Khong bao dam native background che kin chu Trung.

## Moi truong

Wrapper dung Python control cua FilmDubLab va chay Paddle bang Python da cai
cua meme (chi doc): `.venv-libretranslate/Scripts/python.exe`. Khong cai/nang
cap bat ky thu vien nao. Co the override `--ocr-python`, `--ocr-tools`,
`--cuda-path` tren may khac. Mac dinh CUDA 11.8, GPU 0; `-B` va
`PYTHONDONTWRITEBYTECODE=1` tranh ghi pyc vao repo meme.
