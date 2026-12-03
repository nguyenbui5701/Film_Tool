# Phim AI: ChatGPT dịch, local đọc thoại, CapCut biên tập

Toàn bộ công cụ mới nằm trong `D:\Vibecode\FilmDubLab`. Không sửa code,
prompt, batch, venv hoặc file nguồn của pipeline meme.

Workflow phim có sub Trung với một file `.cmd` chạy theo chặng:
xem [WORKFLOW_BATCH_OCR.md](WORKFLOW_BATCH_OCR.md). Cấu hình video/job/template
trong `film_workflow.json`; không thay các lệnh riêng bên dưới.

## Luồng dữ liệu

1. Video gốc -> ASR -> `dialogue.json` nháp, duyệt nguyên văn/người nói.
2. `translation-request.json` + `Prompt_film_translation_v1.txt` -> ChatGPT
   -> `translations.vi.json`. Không đưa draft CapCut cho ChatGPT.
3. Import JSON -> duyệt lời -> VieNeu Trúc Ly -> chọn take -> Demucs -> phối.
4. Bản phối -> `capcut-input.json` chứa phụ đề Việt, timing và tham chiếu audio.
5. Video gốc + WAV nền + WAV lời Việt + `capcut-input.json` + template phim
   -> project CapCut riêng.

Tiếng gốc giữ nguyên, volume=1 theo lựa chọn người dùng. **Phải tắt tiếng
video gốc trong CapCut trước khi nghe bản phối hoặc export**, nếu không sẽ
nghe chồng tiếng gốc và tiếng Việt. Không nhập thêm `mix.vi.wav` vào cùng
hai track nền/lời: làm vậy sẽ nhân đôi âm thanh.

## 1. Nhận dạng lời nói

Nếu phim có phụ đề Trung rõ trên hình, có thể dùng nhánh Paddle OCR riêng:
xem [WORKFLOW_CHINESE_SUBTITLE_OCR.md](WORKFLOW_CHINESE_SUBTITLE_OCR.md).
Nhánh này chọn vùng sub Trung để tránh hàng Nhật, tạo job mới và giữ ASR để
đối chiếu; không thay workflow ASR bên dưới hoặc pipeline meme.

Ví dụ video mới, đổi `film_new` thành tên job chưa có:

```powershell
cd D:\Vibecode\FilmDubLab
.\run.cmd init --job film_new "D:\video\film_new.mp4"
.\run.cmd transcribe --job film_new --language zh
```

`zh` cho tiếng Trung, `ko` cho tiếng Hàn, `auto` nếu chưa chắc. Sửa/duyệt
`jobs\film_new\dialogue.json`: start/end, nguyên văn ASR, `kind`.
ASR mới mặc định gán toàn bộ lời đọc cho `narrator`, giọng VieNeu Trúc Ly.
Đây là một người đọc chung, không phải nhận diện người nói thật trong video.
Không cần sửa speaker hoặc chạy `cast` thủ công cho workflow một giọng.
Đặt `dub=false` cho mục không phải lời nói; không đọc tên trên hình.
Với job cũ còn `unassigned`, chạy `run.cmd assign-narrator --job film_new` một lần.
Lệnh sao lưu dialogue trước khi đổi, bỏ chọn take của câu đổi speaker/giọng,
không tự duyệt bản dịch/timing hoặc quyền xuất bản. Sau đó export request mới.
Chỉnh `listen.html`/`listen.cast.html` không thay đổi dữ liệu trong `dialogue.json`.
Chỉ sửa `original` khi đã đối chiếu nguyên văn; lưu đề xuất chưa chắc trong
`source_text_proposed`. Đổi nguyên văn/timing sau export thì phải export mới.

## 2. Dịch qua ChatGPT

```powershell
.\run_film_translation.cmd export --job film_new `
  --output "D:\Vibecode\FilmDubLab\jobs\film_new\translation-request.json"
```

Gửi đúng hai file: JSON vừa xuất và `Prompt_film_translation_v1.txt`.
Lưu JSON trả về thành `jobs\film_new\translations.vi.json`, rồi chạy:

```powershell
.\run_film_translation.cmd import --job film_new `
  --translations "D:\Vibecode\FilmDubLab\jobs\film_new\translations.vi.json"
```

Python kiểm tra video hash, request revision, đủ ID, đúng thứ tự, nguyên văn.
Không dùng ID từ bản ASR khác. Import có backup `dialogue.before-translation-*`;
chỉ sửa lời Việt/chỉ dẫn diễn/thông tin review, không đổi speaker/timing/source.
Lời thay đổi làm take cũ hết hiệu lực; không tự chọn hoặc duyệt take mới.

Prompt phim giữ dịch tự nhiên, ngữ cảnh, vai vế và tên từ tinh thần V1.3.3,
nhưng bỏ mặc định trend/meme, số dòng OCR, màu role meme và censor dạng dấu
chấm. `spoken_vi` dùng cho đọc; `subtitle_vi` cùng nghĩa, tối đa hai dòng.
Python không chứng minh được hai trường luôn cùng nghĩa: vẫn cần đọc duyệt.
Không gửi video lên cloud tự động; chỉ những file bạn chủ động đưa ChatGPT.

## 3. Đọc thoại và tách nền

Sau khi đọc duyệt bản dịch:

```powershell
.\run.cmd approve-audition --job film_new
.\run.cmd generate --job film_new --for-review
.\run.cmd separate --job film_new
```

Mặc định dùng một giọng Trúc Ly cho toàn bộ lời đọc. Chỉ dùng lệnh `cast` nếu
chủ động muốn đổi giọng hoặc chuyển sang workflow nhiều vai.
`generate` chỉ sinh take 1 cho mỗi câu và tự chọn để phối thử, không cần chạy
`choose` từng câu. Vẫn nghe `listen.cast.html` hoặc preview để kiểm tra phát âm,
nhịp và câu quá dài; lựa chọn tự động không phải xác nhận đã nghe đạt.
Nếu job cũ đã sinh giọng, chỉ chọn take 1 có sẵn mà không sinh lại bằng:

```powershell
.\run.cmd choose-first --job film_new
```

Lệnh generate/separate dùng các môi trường đã có; chưa có thì chạy
`setup.ps1 -Component vieneu` và `setup.ps1 -Component demucs` riêng.
Giữ quy trình nghe duyệt nền: không tự coi no_vocals sạch hoàn toàn. Render
vẫn yêu cầu xác nhận nền đã nghe, không có tiếng gốc và hash không thay đổi;
xem phần duyệt nền trong README. Không tự bật các flag quyền sử dụng thay bạn.
Sau khi chính bạn nghe nền và xác nhận không còn thoại gốc, hiệu ứng chấp nhận
được, ghi nhận bằng lệnh riêng cho bản phối thử (không xác nhận quyền xuất bản):

```powershell
.\run.cmd review-background --job film_new --no-source-speech --effects-ok
```

```powershell
.\run.cmd render --job film_new --name review_v1 --for-review --background-gain-db -6
```

Output `dialogue.vi.wav` đã căn cả video; `mix.vi.wav` dùng nghe preview.
Với CapCut, dùng WAV lời này và WAV nền riêng; gain nền lưu trong JSON.
Mặc định render dùng `--timing-window following-gap`: câu dài được dùng khoảng
nghỉ ngay sau, giữ nguyên điểm bắt đầu, không lấn câu kế tiếp hoặc cuối video.
Tốc độ được tính riêng từng câu từ WAV/khung khả dụng, không áp một tốc độ chung.
Câu vừa giữ 1,0x; sau khi dùng khoảng nghỉ, câu còn dài chỉ tăng đúng tỷ lệ cần thiết.
`--max-tempo` đặt trần (mặc định 1.4, cho phép 1.0-2.0), không phải tốc độ cố định.
Ví dụ 1,12s trong 0,96s cần khoảng 1,167x. Không cắt chữ và không lấn lượt sau.
Sau atempo, code đo lại WAV, chỉ hiệu chỉnh trong trần đã chọn. Câu vượt trần vẫn
dừng và báo để sửa lời/timing; tăng trần không bảo đảm giọng tự nhiên. Các câu trên
1,10x được đánh dấu `needs_listening_review` để nghe lại. Dùng `--max-tempo 1.1`
để quay về giới hạn cũ. WAV nguồn và lời thoại không bị sửa khi render.
Phụ đề giữ đến khi đọc xong; không sửa timing ASR trong `dialogue.json`.
Dùng `--timing-window strict` để giữ cách cũ. `--timing-mode fill` chỉ dùng với strict.
Nếu render báo vượt thời lượng, xem `jobs\film_new\render-timing-issues.json`:
báo cáo liệt kê toàn bộ take đang chọn bị vướng, ID, câu Việt và khoảng nghỉ phía sau.
`planned_takes` chứa tỷ lệ dự kiến từng câu đã qua kiểm tra; tỷ lệ thực tế sau
encode nằm trong `renders/<tên>/render.json`, kèm trần và cờ cần nghe lại.
`proposed_gap_extensions` liệt kê các câu dự kiến dùng thêm khoảng nghỉ. Vẫn nghe/xem
preview để kiểm tra ranh giới cảnh; thuật toán không tự phát hiện scene cut.
Kiểm tra ASR nếu slot ngắn bất thường.

## 4. Xuất gói phụ đề cho CapCut

```powershell
.\.venvs\control\Scripts\python.exe -X utf8 prepare_capcut_film.py `
  --job film_new --render review_v1 `
  --output "D:\Vibecode\FilmDubLab\jobs\film_new\capcut-input.json"
```

Gói mới dùng `style.source="template"`, `layout.mode="template"` và `covers=[]`.
Builder lấy font, size, màu chữ, native background và vị trí text từ template,
không thêm ô đen riêng. `--cover-config` cũ vẫn đọc được nhưng không tạo cover
trong chế độ template. Không cần truyền flag này cho workflow mặc định.

**ASR không cung cấp bbox.** Native background chỉ đi cùng phụ đề; không bảo đảm
che hết chữ Trung hoặc nhãn ở nơi khác. Chưa tự dịch nhãn tên thành lời đọc.

## 5. Dựng project CapCut

Chuẩn bị một lần template phim trên máy hiện tại, gồm một video segment thông
thường, canvas 9:16 và một text/subtitle mẫu với font, size, màu, background,
vị trí mong muốn. Thêm một WAV mẫu rất hữu
ích để đối chiếu schema phiên bản CapCut; không bắt buộc trong kiểm tra tự động.
Pilot dùng template `ai_film_template`. Cần xem lại project mới trong UI để nghiệm thu.

Cài môi trường builder độc lập (chỉ Pillow, không model hoặc CUDA):

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Component capcut
```

Sửa `TEMPLATE_PROJECT` và danh sách `call :build` trong
`build_film_projects_batch.cmd`, đóng CapCut rồi chạy:

```powershell
& "D:\Vibecode\FilmDubLab\build_film_projects_batch.cmd"
```

Mỗi dòng batch nhận: JSON phụ đề, video gốc, WAV nền, WAV lời Việt, tên project.
Giữ tiếng gốc để bạn tự mute. Builder mặc định dùng `--layout-mode template`:
canvas 9:16 của template, giữ size/màu/native background và transform text mẫu.
Video gốc đặt giữa theo aspect-fit, không kéo méo hoặc tự crop; video ngang có
khoảng trống khi đặt trong canvas dọc. Metadata video nguồn vẫn giữ đúng độ phân giải.
Nền và lời Việt là hai track audio, không phải hai bản mix chứa cùng giọng.
Không tạo PNG hoặc video track để che chữ. Phụ đề là text native chỉnh được trong
CapCut. Chế độ cũ chỉ dùng khi gọi riêng `--layout-mode source-cover`: canvas theo
nguồn, text trắng và cover từ gói JSON cũ có khai báo `covers`.
Audio và font được copy vào `film_assets` của project; video gốc vẫn tham chiếu
đường dẫn input, nên không di chuyển video sau khi dựng.

Không ghi đè project trùng tên. Dùng staging, đồng bộ draft/timeline registry,
metadata, material và cover. Không có `--install` thì dựng vào
`FilmDubLab\project_previews`, không cài vào thư mục CapCut.

Builder đọc lại ba helper đã dùng ổn của meme ở `--meme-tools`, không sửa file,
không chạy Ollama/OCR và không ghi pyc vào repo đó. Cần giữ đường dẫn helper
hoặc chỉ rõ đường dẫn tương ứng khi chuyển máy. Các điều chỉnh film ở file
`build_film_capcut_project.py` riêng, không thay đổi workflow meme.

Schema audio tham khảo mã nguồn [AudioMaterial](https://github.com/GuanYixuan/pyJianYingDraft/blob/main/pyJianYingDraft/local_materials.py)
và [AudioSegment](https://github.com/GuanYixuan/pyJianYingDraft/blob/main/pyJianYingDraft/audio_segment.py).
Đây không phải API chính thức của CapCut; test JSON không thay cho mở project
và nghe/xem thật trên phiên bản CapCut của bạn.

## Clip pilot hiện tại

- Đã xuất `jobs\test_ai_film_chinese_v1\translation-request.v1.json` để bạn xem
  hợp đồng input mới. Không bắt buộc dịch lại clip đã duyệt.
- Đã xuất `jobs\test_ai_film_chinese_v1\capcut-input.v1.json` từ bản phối và sub
  hiện tại; chưa chạy lại ASR/TTS/Demucs.
- Batch dùng template `ai_film_template`, tạo project mới `film_chinese_v2`.
  Project cũ và template không bị sửa. Đổi tên project khi muốn dựng lại.
- Nhãn tên dọc và tiêu đề lớn màu hồng vẫn chưa được Việt hóa trong gói pilot.
