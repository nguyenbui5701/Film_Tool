# Sub karaoke theo WAV Viet

## Preview khi alignment con canh bao

Tu ban bounded-no-gap-padding-v2, align dung moc dau/cuoi cau da biet va khong
chen token ` ...` gia. Chay lai align sau khi cap nhat de tao report moi; report
cu duoc giu nguyen nhung khong dung lai cho policy moi. Khong can render/TTS lai.

Neu align da xu ly du tat ca ID nhung van bao `needs_review`, co the them
`--karaoke-review` vao lenh build da co `--with-subtitles --karaoke` de tao
project nghe/nhin thu (nen dat ten project co hau to `_review_v1`).

- Timing day du, dung thu tu, trong khung cau nhung diem token thap: van to vang,
  co canh bao de nghe. Diem token khong phai do tin cay timestamp da hieu chuan.
- Thieu/sai timing, tu 0 giay hoac khong du frame: ca cau giu sub trang,
  vien/shadow den. Khong tu chia deu timestamp hoac to vang theo moc gia.
- Giu blur/mask, video va audio nhu cu. Chi thay cach hien sub trong project moi.
- File `karaoke-review.json` trong project liet ke tung ID, timing va ly do.
- Khong sua `complete` cua alignment, khong duyet am tham, khong bo qua check
  signature/WAV/script/ID. Report partial/khac render van bi tu choi.
- Bo flag nay de quay ve che do strict nhu truoc.

Khong can chay align lap lai lien tuc neu report da day du va canh bao khong doi.

Che do tuy chon: them `--with-subtitles --karaoke` khi dung project.
Bo `--karaoke` de quay lai sub xanh/blur nhu cu. Khong doi OCR, TTS, ban dich,
WAV, config mac dinh hoac project da tao.

## 1. Cai moi truong rieng, mot lan

Chay trong PowerShell tai `D:\Vibecode\FilmDubLab`:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Component alignment
```

Moi truong `.venvs/alignment` dung stable-ts 2.19.1 + faster-whisper medium,
CPU INT8. Khong cai vao cac venv OCR/TTS dang chay. Neu Python mac dinh khong
ton tai, them `-Python "DUONG_DAN_PYTHON_3.10.exe"` vao lenh setup.
Lan chay model dau tien co the tai weights; cache nam trong FilmDubLab.
Component nay la tuy chon, khong duoc cai ngam boi setup `all` cu.

## 2. Can timing tu WAV da render

Khong can generate/render lai neu preview hien tai da dat.

```powershell
.\run_align_karaoke.cmd --job f05_speech_v2 --render review_pace_v1
```

Co the thu ngan truoc (thay ID bang ID that trong job):

```powershell
.\run_align_karaoke.cmd --job f05_speech_v2 --render review_pace_v1 --ids line_001 line_010
```

Sau khi test, chay lenh khong co `--ids` de hoan thanh tat ca cau. Cache cac cau
da dat se duoc dung lai. Report nam trong `jobs/<job>/renders/<render>/karaoke/`.
Report sample khong thay the report full. Neu co `needs_review`, xem `issue`
va gui ID/report de kiem tra; khong doi `complete` bang tay de vuot kiem tra.
Report moi luu `candidate_words` cho cau co timing nhung chua qua kiem tra,
kem ten tu, moc thoi gian hoac probability gay canh bao. Diem thap cua model
khong tu dong co nghia ban dich sai. Can nghe/doi chieu truoc khi chap nhan.
Neu report cu bao loi chung cho tat ca cau do kieu so numpy, cap nhat code
roi chay lai lenh align (khong can generate/render/cai thu vien lai).

Cong cu dung loi Viet da duyet lam transcript de can vao audio, khong lay loi
ASR moi de thay ban dich. Can truc tiep tren `dialogue.vi.wav` sau render,
bao gom pacing/tempo cuoi cung; khong can vao WAV TTS goc roi doan ty le.
Timing model van co the sai, dac biet voi loi qua nhanh; can nghe thu.
Khong tu chia deu thoi gian khi can loi that bai.

## 3. Tao project moi

Dong CapCut, dung ten project chua ton tai:

```powershell
.\run_build_voice_project.cmd --job f05_speech_v2 --render review_pace_v1 --template-project "$env:LOCALAPPDATA\CapCut\User Data\Projects\com.lveditor.draft\sr14_end" --project-name f05_karaoke_v1 --with-subtitles --karaoke --original-gain-db -6 --dialogue-gain-db 3 --install
```

Kieu hien thi:
- Ca cau hien day du, chu trang; phan da doc chuyen vang `#F0FF00` va giu vang.
- Vien den muc 30 theo mapping native hien dung (rich-text stroke width 0.06),
  kem shadow den. Can xac nhan so Stroke trong ban CapCut cua ban sau khi mo.
- To mau theo tung don vi cach boi khoang trang (am tiet tieng Viet), tai moc
  bat dau cua don vi do; khong phai hieu ung quet lien tuc qua tung pixel chu.
- Moc doi mau snap toi frame ke tiep, cham toi da mot frame so voi alignment.
- Font, co chu, vi tri lay tu look project; ca cau khong bi thay bo cuc theo tu.
- Blur/mask giu span cua ca cau, khong tach nho theo tung tu; overlay video tat tieng.
- Thoai Viet +3 dB, video goc -6 dB, khong them track nhac nen.

Karaoke hien `spoken_vi` de khop audio; `subtitle_vi` da luu khong bi sua.
Neu hai ban nay khac nhau, che do karaoke se hien loi thuc su duoc doc thay vi
ban sub rut gon. Sub thuong van dung `subtitle_vi` nhu truoc.

Project gom cac text segment noi tiep, moi segment van giu nguyen ca cau va chi
doi mau cac rich-text range. Vi vay timeline co nhieu clip text hon sub thuong;
day khong phai animation karaoke doc quyen/Pro cua CapCut. Sua ca cau sau nay
nen sua job, render/can lai neu loi doc doi, roi dung project moi.

## Kiem tra

1. Truoc tu dau tien: chu trang; moi tu chuyen vang khi gi ong doc toi.
2. Vi tri/font/co chu khong nhay khi doi mau; tat ca phan chu van hien day du.
3. Ca cau vang khi doc xong; khoang giua hai cau khong con sub hoac blur.
4. Mask che dung hang chu Trung cua video nay; co the can chinh vi tri mask.
5. Neu doi WAV, render, loi doc hoac timing, chay can lai. Khong dung report cu.

## Tai lieu ky thuat

- Stable-ts alignment API: https://github.com/jianfch/stable-ts#alignment
- Mapping stroke tham khao va native rich text: https://github.com/GuanYixuan/pyJianYingDraft/blob/main/pyJianYingDraft/text_segment.py

Khong dung checkpoint wav2vec2 Vietnamese mac dinh cua WhisperX cho buoc nay.
Khong can tai model OCR/ASR tieng Trung/Han hoac cap lai quyen gi ong TTS.
# Portrait Source Layout

For portrait 9:16 source videos, add `--subtitle-format 9:16` to the build
command. Subtitles and mask share one region instead of inheriting separate
positions from a landscape reference. Timing/alignment is reused unchanged.
See `CAPCUT_VOICE_ONLY.md` for the preset and `--subtitle-rect` override.
