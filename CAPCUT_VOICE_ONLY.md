# CapCut: video goc va thoai Viet

Che do rieng, khong thay doi workflow project co phu de hien tai.

- Mot track video goc, tieng goc BAT, volume -6 dB mac dinh.
- Mot track dialogue.vi.wav tu render da chon, volume +3 dB mac dinh.
- Khong sub, screen text, mask, blur, cover hoac track background rieng.
- Chu Trung da nam trong video goc van hien nguyen, khong duoc xoa/che.
- Khong dung mix.vi.wav (file nay da tron nen). Khong chay lai OCR, TTS hay render.
- Gain duoc dat tren segment CapCut, khong encode lai WAV. Nghe kiem tra clipping
  va tieng goc chong len thoai Viet; +3/-6 dB khong dam bao moi cau deu can bang.
- Canvas lay tu template, video aspect-fit, khong giu effect/crop cua video donor.
  Template khong can text mau. Nen dung template sach mot video nhu sr14_end.
- Template, video nguon va render cu khong bi sua. WAV duoc copy vao project moi.

## Video hien tai

Dong CapCut, sau do chay mot dong trong PowerShell:

```powershell
& "D:\Vibecode\FilmDubLab\build_test_film5_voice_only.cmd"
```

Project moi: `test_film5_voice_only_v1`, tu job `test_film5_speech_v2`, render
`review_pace_v2`. Khong doc config film_workflow.auto.example.json dang tro toi
test_film4. Mo lai CapCut de kiem tra. Khong can tat tieng video goc.
Neu ten project da ton tai, doi --project-name trong file CMD; khong ghi de.

## Video khac / muc am luong khac

```powershell
.\run_build_voice_project.cmd --job TEN_JOB --render TEN_RENDER --template-project "DUONG_DAN_TEMPLATE" --project-name TEN_PROJECT_MOI --original-gain-db -6 --dialogue-gain-db 3 --install
```

Bo --install de tao ban thu trong FilmDubLab/project_previews thay vi cai vao CapCut.
Script tu lay video va dialogue.vi.wav tu job/render; khong can JSON phu de hoac
file nen. Render phai khop script, video va selected takes cua job hien tai.
Khong tu phe duyet quyen su dung phim/giong; day la tao project de chinh sua/nghe.
# Optional Vietnamese Subtitles And Mask

For word-aligned white-to-yellow karaoke, see `KARAOKE_HUONG_DAN.md`.
The optional `--karaoke` flag requires a separate alignment of the final WAV;
it is off by default and does not change ordinary subtitle projects.

Use the same command with `--with-subtitles` and a new project name:

```powershell
.\run_build_voice_project.cmd --job f05_speech_v2 --render review_pace_v1 --template-project "$env:LOCALAPPDATA\CapCut\User Data\Projects\com.lveditor.draft\sr14_end" --project-name f05_subtitles_v1 --with-subtitles --original-gain-db -6 --dialogue-gain-db 3 --install
```

This keeps original audio at -6 dB and Vietnamese dialogue at +3 dB, with no
separate background track. Subtitles use `subtitle_vi` (or `spoken_vi` when absent)
and the validated render timing. No OCR, translation, TTS or render is rerun.

The default read-only look project is `f04_full_ai_film_ocr_v2` in the default
CapCut project root. Override with `--subtitle-look-project "PATH"` if needed.
It provides blue #008EFF text, white stroke and a 50% Blur with an inverted
Rectangle overlay. Blur and mask intervals exactly match Vietnamese subtitles;
the duplicate video layer is muted. Font, size and placement follow the look
project. The template canvas must be 9:16 and match the look aspect ratio.

Check the rectangle position in CapCut for each new video: copying this look
does not detect where Chinese subtitles appear. This is a blur cover, not text
removal, and it only applies while Vietnamese subtitles are visible. This mode
exports spoken captions, not additional screen-text labels.

Close CapCut before installing. Existing projects are never overwritten.
For the existing test-film job, `build_test_film5_subtitles.cmd` is a shortcut;
`build_test_film5_voice_only.cmd` remains unchanged.

## Separate Layout For Portrait Source (9:16)

Add `--subtitle-format 9:16` to `run_build_voice_project.cmd --with-subtitles`.
This creates a 1080x1920 canvas and places both the text center and inverted
Rectangle mask using the same source-video region. The template and look project
remain read-only; existing commands default to `--subtitle-format template` and
retain their old layout. A landscape source is rejected in this portrait mode.
Font, native size, karaoke timing, Blur 50%, audio and subtitle intervals stay
unchanged. No OCR, TTS, render or word alignment needs to run again.

The starting region is x=4%, y=74%, width=92%, height=8% of the source frame.
Its center is at 78% height. This is a preset, NOT automatic Chinese subtitle
detection. Check coverage in CapCut before export, including longer captions.
For another subtitle lane, add `--subtitle-rect X Y WIDTH HEIGHT` in source
pixels (top-left origin), e.g. `--subtitle-rect 40 1440 1000 120` for a 1080x1920
video. Both the text and mask move together. The rectangle must stay in-frame.

Example (one PowerShell line; close CapCut first):

```powershell
.\run_build_voice_project.cmd --job a1 --render review_pace_v1 --template-project "$env:LOCALAPPDATA\CapCut\User Data\Projects\com.lveditor.draft\sr14_end" --project-name a1_karaoke_9x16_v1 --with-subtitles --subtitle-format 9:16 --karaoke --karaoke-review --original-gain-db -18 --dialogue-gain-db 6 --install
```

Choose a new project name each time. The command builds a new project; it does
not move subtitles or masks in a project you already edited in CapCut.
