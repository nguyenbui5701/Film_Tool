# FilmDubLab / FILM-DUB1

Pilot lồng tiếng Việt độc lập, CPU trước. Không sửa PaddleOCR, ProPainter,
prompt meme, CapCut builder, CUDA hoặc các venv của Project1.

Video thử: `D:\Vibecode\Project1\video\test_ai\test_ai_film_v1.mp4`.
Job đã khởi tạo: `jobs\test_ai_film_v1` (472 frame, 24 FPS, 1920x1080).
Không chạy lại `init` cho job này. Audio gốc được sao thành WAV 48 kHz stereo;
nguồn mono vẫn là mono về nội dung, không có hiệu ứng stereo giả.

## 1. Cài thư viện riêng

Mở PowerShell, không cần activate venv cũ:

```powershell
cd D:\Vibecode\FilmDubLab
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -Component all
```

Chỉ muốn chép lời trước, dùng `-Component asr` thay `all`. `control` đã cài.
Sau đó cài lần lượt `vieneu`, `zerotts`, `demucs` khi cần. Script mặc định dùng
`C:\Python\Python310\python.exe`; máy khác truyền `-Python "...python.exe"`
(Python 3.10). Cần `ffmpeg` và `ffprobe` có trên PATH.

Mỗi engine có venv riêng trong `.venvs`. VieNeu và ZeroTTS dùng ONNX CPU;
Demucs dùng Torch/Torchaudio 2.5.1 CPU. Không cần cài thêm CUDA/cuDNN.
SDK được chốt phiên bản trong `requirements`; phiên bản thư viện thực cài
được lưu vào `locks`. Weights tải ở lần gọi engine đầu, vào `cache`.
Lần đầu cần mạng và dung lượng đĩa cho nhiều model/venv. Sau khi tải đủ,
có thể chạy local; không có API gửi nội dung thoại lên cloud trong adapter.
Muốn cấm mọi kiểm tra Hugging Face qua mạng, sau khi tải đủ:

```powershell
$env:HF_HUB_OFFLINE = "1"
```

SDK cố định không đồng nghĩa weights upstream bất biến: giữ nguyên cache cho
một vòng thử nghiệm; không cập nhật/xóa cache giữa hai lượt so sánh giọng.

## 2. Chép lời và duyệt lượt nói

```powershell
.\run.cmd transcribe --job test_ai_film_v1
```

faster-whisper medium CPU INT8 tự phát hiện ngôn ngữ. Đây chỉ là bản nháp,
không diarization. Lần đầu tải model có thể lâu; CLI in heartbeat mỗi 15 giây.

Đã chuẩn bị thêm job độc lập `test_ai_film_chinese_v1` cho clip tiếng Trung
`test_ai_film_chinese_v1.mp4` (614 frame, 30 FPS, khoảng 20,57 giây):

```powershell
.\run.cmd transcribe --job test_ai_film_chinese_v1 --language zh
```

Không cần cài lại ASR hoặc tải lại medium. `--language ko` dùng khi đã biết
nguồn là tiếng Hàn; mặc định `auto` giữ cách chạy cũ. Khi chỉ định ngôn ngữ,
`language_probability` là `null`, không phải xác suất nhận diện 100%.
Không ép một ngôn ngữ cho clip có chuyển tiếng giữa các lượt nói. Mỗi job giữ
transcript, cast, take và nền riêng; không sao chép timing từ clip khác.

Mở `jobs\test_ai_film_v1\dialogue.json` và đối chiếu audio/video:

- Xác nhận `language`, câu nói còn thiếu hoặc nhận sai.
- Tách/gộp dòng theo lượt nói thật; đặt ID duy nhất như `line_001`.
- Sửa `start/end` theo giây tuyệt đối từ đầu clip; không dùng OCR làm timestamp thoại.
- Đặt `speaker` ổn định: `woman_a`, `man_a`... Không dùng tên diễn viên làm giọng clone.
- Điền `spoken_vi` tự nhiên, đúng vai vế, nhịp phim; `direction` ghi hướng diễn để người duyệt đọc.
- `kind` là `speech` hoặc `narration`. Tên, địa danh, logo hoặc chữ phụ đề trùng
  không phải lượt nói riêng: bỏ dòng đó hoặc đặt `dub: false`.
- Không dùng censor dạng `c.h.e.t`, không chèn tag `[laugh]` hoặc hiệu ứng tự bịa.
- Có thể thêm `ocr_ids` để tham khảo, nhưng không thay schema/file OCR.

`prepare_dialogue_vi.txt` là prompt hỗ trợ biên tập riêng, không phải prompt meme.
Nếu dùng ChatGPT, chỉ gửi phần thoại cần biên tập; không gửi rồi ghi đè toàn bộ
project hoặc tự tin vào timing do model đề xuất. Người dùng vẫn phải duyệt.

```powershell
.\run.cmd review --job test_ai_film_v1
.\run.cmd approve-audition --job test_ai_film_v1
```

Mở `jobs\test_ai_film_v1\listen.html` để nghe audio và các take đã sinh.
`approve-audition` chỉ duyệt câu chữ và người nói để tạo WAV nghe thử độc lập;
không chốt timing, không cho phép generate toàn bộ thoại hoặc render video.
`approve-script` là xác nhận của bạn rằng ngôn ngữ, nghĩa, người nói, timing đã đúng.
Mọi sửa nội dung/timing sau đó đều yêu cầu duyệt lại. CLI không tự dịch bằng OCR/Ollama.

## 3. Nghe thử hai engine, hai vùng giọng

### Bộ thử đã chuẩn bị cho clip tiếng Trung

Hai engine đã có catalog trong job `test_ai_film_chinese_v1`. Bộ thử dùng
`line_001` và `line_006`, bốn preset trong `audition-voices.json`:

- VieNeu: Trúc Ly (nữ Bắc, tự nhiên) và Thục Đoan (nữ Nam, kể chuyện).
- ZeroTTS: Mai Chi (trẻ, nhẹ nhàng) và Hà My (trẻ, biểu cảm/hoạt hình).
  Metadata ZeroTTS không ghi vùng giọng; `region` để `unknown`, không gán
  Bắc/Nam theo phỏng đoán. Hà My có thể quá hoạt hình cho phim, cần nghe thực tế.

Chỉ khi đồng ý dùng bản lời Việt nháp trong `dialogue-review.md` để nghe thử:

```powershell
.\run.cmd approve-audition --job test_ai_film_chinese_v1
.\run_chinese_audition.cmd
```

Lệnh tạo 8 WAV, không stretch/mix, không chọn giọng chính. Mở
`jobs\test_ai_film_chinese_v1\listen.html`, nghe hai câu của từng preset và
chọn theo tự nhiên/hợp vai/phát âm, không chỉ theo số giây. Chưa xác nhận đủ
hai vùng Bắc/Nam cho ZeroTTS. Quyền dùng preset khi xuất bản vẫn cần duyệt.

`--voice-set` đọc UTF-8 nên tên có dấu không phụ thuộc code page CMD. Bốn
flag vùng giọng cũ vẫn hoạt động nếu đã xác minh vùng của cả bốn preset.

### Chọn giọng khác

```powershell
.\run.cmd voices --job test_ai_film_v1 --engine vieneu
.\run.cmd voices --job test_ai_film_v1 --engine zerotts
```

Danh sách lưu trong `*.voices.json`. Chọn voice ID từ danh sách thật;
đối chiếu mô tả và nghe để xác nhận Bắc/Nam, không đoán chỉ qua tên preset.
Không mặc định rằng mọi bản model đều có đủ preset phù hợp cả hai vùng.
Nếu không có, ghi nhận thiếu lựa chọn, không clone người thật để bù.

Lệnh dưới là **mẫu**: thay bốn `ID_...` và hai line ID bằng lựa chọn thật:

```powershell
.\run.cmd audition --job test_ai_film_v1 --ids line_001 line_002 `
  --vieneu-north "ID_VIENEU_BAC" --vieneu-south "ID_VIENEU_NAM" `
  --zerotts-north "ID_ZEROTTS_BAC" --zerotts-south "ID_ZEROTTS_NAM"
```

Sinh 8 WAV, nghe trong `listen.html`. Đánh giá: tự nhiên, hợp vai, phát âm,
ngắt nghỉ, cảm xúc; không chọn chỉ vì nhanh hơn. Vai khác giới có thể cần bộ
thử riêng với hai câu đại diện khác. Khu vực giọng trong bảng là lựa chọn của
người dùng, không phải kết quả phân loại giọng tự động.

VieNeu v3 Turbo bỏ qua `style`. Adapter **không** truyền `direction` vào model
như một nút điều khiển cảm xúc. Notes chỉ phục vụ duyệt; thay wording/dấu câu
và chọn preset/take mới là cách thử diễn ở pilot. Không thêm tiếng thở/cười.

## 4. Khóa giọng và duyệt từng câu

### Clip tiếng Trung: Trúc Ly đã được chọn

Người dùng đã khóa Trúc Ly cho vai `lin_dong_li`. Để sinh đủ sáu câu,
mỗi câu một bản đọc (take 1), không tự duyệt timing:

```powershell
& "D:\Vibecode\FilmDubLab\run_chinese_voice_review.cmd"
```

Script gọi `generate --for-review`, yêu cầu lời thoại đã được duyệt nghe thử
bằng `approve-audition` (job này đã duyệt). Không thay `approved_script`,
quyền xuất bản hoặc duyệt nền. Take 1 được tự chọn cho bản phối thử, không phải
xác nhận đã nghe đạt. WAV cũ được tái sử dụng nếu hash và spec vẫn khớp.

Mở `jobs\test_ai_film_chinese_v1\listen.cast.html` để chỉ nghe Trúc Ly;
`listen.html` vẫn giữ cả các giọng đối chứng. Mỗi câu có audio gốc theo mốc
ASR để so sánh. Chọn theo độ tự nhiên, phát âm và nhịp; phản hồi có thể ghi
theo từng câu. Take 1 mặc định được chọn; take 2 cũ không bị xóa nhưng không
được tạo thêm trong `generate`.

`timing-review.json` báo độ dài mỗi take và ước tính xử lý:

- `fits_naturally`: giữ tốc độ, còn khoảng nghỉ nếu câu ngắn hơn slot.
- `needs_speedup`: dự kiến tăng tốc theo độ lệch thực tế, trong trần `--max-tempo`
  (mặc định 1.4). Không tăng mọi câu lên trần; câu trên 1,10x được đánh dấu nghe lại.
- `needs_rewrite_or_timing_review`: quá dài, không được tự ép hoặc cắt chữ.
- `stale_or_missing`: lời/giọng/file không còn khớp; chưa dùng để phối.

Báo cáo này chỉ kiểm tra kỹ thuật, không xác nhận diễn xuất hoặc timing chính xác.

### Job khác

Chọn mỗi vai một preset. Ví dụ (thay ID):

`generate` mặc định vẫn yêu cầu duyệt cả timing bằng `approve-script --job ...`.
`generate --for-review` dùng duyệt nghe thử và tự chọn take 1 cho `render --for-review`,
không tự duyệt take cuối hoặc cho phép render chính thức.

```powershell
.\run.cmd cast --job test_ai_film_v1 --speaker woman_a `
  --engine vieneu --voice "ID_DA_CHON" --gain-db 0 --rights-reviewed
.\run.cmd generate --job test_ai_film_v1
```

`--rights-reviewed` chỉ dùng sau khi xác nhận quyền dùng preset. Mỗi câu sinh
một take (take 1), dùng chung giọng theo vai. Chạy lại tái sử dụng WAV có hash/spec khớp;
chỉ sinh câu thay đổi hoặc file bị thiếu/hỏng. Receipt ghi sau mỗi WAV, nên
Ctrl+C không làm mất các câu đã hoàn tất. Nếu vẫn đọc đều, sửa câu/ngắt nghỉ rồi
thử lại hoặc dừng pilot. Chạy `choose-first --job ...` để chọn take 1 đã có mà không sinh lại.

Trong `listen.html`, lấy mã take ngay trên nút phát:

```powershell
.\run.cmd choose --job test_ai_film_v1 --line line_001 --take "line_001-MA_TAKE"
```

Lệnh `choose` chỉ cần khi chọn thủ công hoặc xác nhận từng take cho render chính thức.
Workflow phối thử mặc định đã tự chọn take 1. Không sửa WAV đã
duyệt ở bên ngoài: hash thay đổi sẽ bị từ chối. Sửa script thì duyệt script,
chạy `generate` (cache giữ câu không đổi), nghe/chọn lại các take trước render.

## 5. Tách và duyệt nền

Với clip tiếng Trung, sau khi chạy xong lệnh sinh giọng, chạy riêng:

```powershell
& "D:\Vibecode\FilmDubLab\run_chinese_background.cmd"
```

Lần đầu script cài Demucs/Torch CPU vào venv riêng, rồi tải weights và tách
`vocals.wav`/`no_vocals.wav`. Không chạy đồng thời hai lệnh nặng trên CPU.
Không tự duyệt nền. Nghe `no_vocals.wav` ở đoạn có thoại và đoạn cuối không
có thoại, so với `original.wav`, rồi báo còn tiếng Trung/nhạc hoặc SFX bị mất.
Nếu cài hoặc tách lỗi, script dừng; không dùng lại thoại gốc làm fallback.

```powershell
.\run.cmd separate --job test_ai_film_v1
```

Demucs `htdemucs`, CPU, xuất `stems\htdemucs\original\vocals.wav` và
`no_vocals.wav`. Nghe riêng nền, so với audio gốc: tiếng thoại còn sót?
Tiếng nước, bước chân, ambience bị mất? Demucs là model tách nhạc,
không bảo đảm nền phim mono sạch. Không tự dùng lại audio gốc khi thất bại.

Chỉ khi nền đạt và có quyền dùng:

```powershell
.\run.cmd approve-background --job test_ai_film_v1 `
  --no-source-speech --effects-ok --rights-reviewed
```

Nếu chưa đạt, sửa riêng trong audio editor hoặc dùng nền/SFX có quyền sử dụng,
căn t=0 và giữ đủ thời lượng rồi nhập file mới:

```powershell
.\run.cmd approve-background --job test_ai_film_v1 --file "D:\audio\background-reviewed.wav" `
  --no-source-speech --effects-ok --rights-reviewed
```

Không có tùy chọn bỏ qua kiểm tra để âm thầm trộn thoại gốc.

## 6. Phối âm và preview

```powershell
.\run.cmd render --job test_ai_film_v1 --name v1 --background-gain-db -6
```

Mặc định `--timing-mode natural`: giữ nguyên điểm bắt đầu đã duyệt. Nếu câu
ngắn hơn slot, giữ tốc độ 1x và để khoảng nghỉ tự nhiên đến lượt tiếp theo.
Chỉ câu dài mới tăng tốc vừa đủ, tối đa 1,10x. Không kéo câu ngắn để lấp slot.
Chế độ cũ `--timing-mode fill` cố khớp slot, trong giới hạn 0,90-1,10x.
Quá giới hạn phải sửa lời/sinh lại hoặc duyệt lại timing, không cắt chữ.
FFmpeg có thể làm tròn độ dài sau atempo: đo WAV thật, thử lại có giới hạn,
không vượt 1,10x. Sai thời lượng dự kiến hơn 100 ms, vượt slot, lấn câu kế
hoặc vượt cuối video đều làm render dừng. Hai vai nói đè nhau cần xử lý thủ công.
`gain-db` mỗi vai và `background-gain-db` cần nghe chỉnh lại cho cảnh cụ thể.
Limiter giảm rủi ro clipping, không thay thế nghiệm thu bằng tai; không thêm reverb.

Kết quả `jobs\test_ai_film_v1\renders\v1\`:

- WAV từng câu đã fit (giữ nguyên WAV thô đã chọn trong `takes`).
- `dialogue.vi.wav`: track thoại Việt toàn clip, 48 kHz.
- `mix.vi.wav`: nền đã duyệt + thoại Việt, 48 kHz.
- `preview.vi.mp4`: copy video stream gốc, chỉ thay audio, không `-shortest`.
- `render.json`: thông tin take, gain, tempo, hash và kết quả probe để truy vết.

Không ghi đè render cũ: lần sau dùng `--name v2`. Chỉ publish thư mục render
khi FFprobe xác nhận resolution/FPS/frame count/start time/duration hợp lệ.
Có thể đưa `mix.vi.wav` vào CapCut thủ công; chưa tích hợp builder meme.

### Phối thử trước khi duyệt timing cuối

`choose --for-review` lưu lựa chọn take chỉ để nghe thử. `render --for-review`
dùng script đã duyệt audition, các take đã chọn bằng chế độ này và nền có
phản hồi nghe được lưu kèm SHA-256 (`background.listening_review`), xác nhận
không còn thoại gốc. File nền hoặc take thay đổi sẽ bị từ chối.
Chế độ này không tự duyệt timing cuối, quyền xuất bản hoặc các take khác.
Lệnh `render` thông thường vẫn giữ toàn bộ kiểm tra duyệt cuối.

```powershell
.\run.cmd choose --job test_ai_film_chinese_v1 --line line_001 --take <take-key> --for-review
.\run.cmd render --job test_ai_film_chinese_v1 --name review_v1 --for-review --background-gain-db -6
```

`render.json` ghi `review_only=true`. Chỉ dùng bản này để nghe duyệt cân bằng
lời/nền và nhịp theo cảnh; chưa thêm phụ đề hay xác nhận dùng để xuất bản.

### Phụ đề Việt cho bản phối đã nghe duyệt

`export_subtitles.py` lấy đúng `spoken_vi` và take trong manifest bản phối,
không dịch lại, không đọc nhãn tên. Xuất UTF-8 SRT/VTT và MP4 có track phụ đề
bật/tắt được. Mặc định câu bắt đầu theo WAV đã căn và giữ đến hết lượt nói
để đọc; `--end-policy audio` cho phụ đề kết thúc ngay khi WAV kết thúc.
Không kéo dài hoặc thay đổi âm thanh khi giữ chữ trên màn hình.

```powershell
.\.venvs\control\Scripts\python.exe -X utf8 export_subtitles.py `
  --job test_ai_film_chinese_v1 --render review_v1 --name dark_v2 `
  --cover-config jobs\test_ai_film_chinese_v1\subtitle-cover.json
```

Có `--cover-config`: thêm `preview.vi.dark.mp4`, chữ trắng trên nền tối đặc.
File config chứa hash video, rectangle pixel và các khoảng chữ Trung còn
hiện. Đây là cấu hình thủ công cho pilot, không phải detector dùng chung
mọi video. Nền che có timing riêng, không phụ thuộc độ dài câu Việt.
Không có config: chỉ xuất SRT/VTT và MP4 soft-sub, không thay pixel hình.

Bản nền tối chỉ che dòng thoại phía dưới; nhãn tên dọc và tiêu đề lớn màu
hồng còn nguyên. Chưa chạy ProPainter hoặc OCR ở bước này. Video burn-in
được encode lại, giữ resolution/FPS/frame count/timing; audio copy nguyên
bản phối. Mọi output ở `jobs/<job>/subtitles/<name>`, không ghi đè bản cũ,
không chạm source hoặc pipeline meme. Xem `preview.vi.dark.mp4` để duyệt hình;
`dialogue.vi.srt` dùng nhập phụ đề vào CapCut nếu cần.

## 7. Nghiệm thu và giới hạn

- Đủ câu, đúng người nói; không đọc label hoặc hai bản phụ đề cùng nội dung.
- Giọng ổn định, không đọc kiểu bản tin, cảm xúc hợp vai theo đánh giá người dùng.
- Điểm vào lượt nói bám timing đã duyệt; điểm ra theo WAV Việt thật, không
  lấn câu kế hoặc đổi cảnh. `natural` cho phép kết thúc sớm và giữ khoảng nghỉ;
  độ lệch so với thời lượng dự kiến sau xử lý không quá 100 ms.
- Không còn thoại gốc rõ dưới tiếng Việt, SFX quan trọng không mất đáng kể.
- Clip thật vẫn 472 frame, 24 FPS; không rút ngắn vì track âm thanh.

Nếu TTS vẫn đọc đều hoặc tách nền phá cảnh: dừng tại WAV/preview thử nghiệm,
không chạy hàng loạt. Giấy phép model không thay quyền dùng phim/nhạc gốc.

Kiểm tra code, không tải model:

```powershell
.\.venvs\control\Scripts\python.exe -m unittest -v test_filmdub.py
```

Các test dùng audio tổng hợp và model mock, không xác nhận chất lượng giọng AI.
Weights/engine thật và hiệu ứng nền chỉ được nghiệm thu sau khi nghe pilot.

## Dịch ChatGPT và project phim CapCut

Xem [WORKFLOW_CHATGPT_CAPCUT.md](WORKFLOW_CHATGPT_CAPCUT.md) cho quy trình mới:
ASR -> JSON dịch qua ChatGPT -> import -> TTS/nền -> JSON phụ đề -> project
phim với video gốc, hai audio track và phụ đề dùng style/native background của
template phim 9:16, không thêm ô cover đen. Prompt phim nằm tại
`Prompt_film_translation_v1.txt`; không dùng trực tiếp prompt meme cho TTS.
Pilot dùng template `ai_film_template`; project mới là `film_chinese_v2`.

## Nguồn và giấy phép

- [VieNeu](https://github.com/pnnbao97/VieNeu-TTS),
  [v3 Turbo model card](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Turbo):
  đối chiếu quyền preset/output, không dùng dịch vụ cloud hoặc voice clone.
- [ZeroTTS](https://github.com/zeroweight-ai/ZeroTTS),
  [weights](https://huggingface.co/zeroweight-ai/ZeroTTS): code/weights MIT;
  kiểm tra provenance/quyền preset trước xuất bản. Local SDK không cung cấp
  encoder clone giọng, adapter chỉ dùng preset có sẵn.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper): CPU INT8.
- [Demucs](https://github.com/facebookresearch/demucs): tách nguồn nhạc,
  có thể để sót thoại hoặc làm mất SFX trên phim mono.
- Không sử dụng [F5 Vietnamese ViVoice](https://huggingface.co/hynt/F5-TTS-Vietnamese-ViVoice)
  cho pilot hướng kiếm tiền vì weights CC-BY-NC-SA-4.0.
