# Can nhip WAV truoc render

Day la tang toc WAV sau TTS, khong phai VieNeu tu sinh dien xuat nhanh hon.
Muc tieu la `end-start` trong JSON, chua do thoi gian noi that tu audio goc.
Khong chay ASR, OCR, TTS hoac tach nen lai. Khong doi onset, loi Viet, giong,
chosen_take hoac WAV goc. Cau da vua khung giu nguyen, khong keo cham cho day khung.

## Tao va nghe thu

Chay sau khi da sinh va chon take cho tat ca cau:

```powershell
cd D:\Vibecode\FilmDubLab
.\run_pace_dialogue.cmd --job test_film5_chatgpt --name pace_v1 --max-tempo 1.4
Start-Process "D:\Vibecode\FilmDubLab\jobs\test_film5_chatgpt\pacing\pace_v1\listen.html"
```

`1.4` la tran tong toc do tinh tu WAV goc, khong phai toc do co dinh.
Moi cau duoc tang chi du de vua khung. Trang nghe co ban goc va ban can nhip.
Chua muon dung thi khong truyen --pacing khi render; pipeline cu van giu nguyen.

## Loi can duyet

- `unchanged`: WAV da vua khung, khong tao ban sao.
- `paced`: da tao ban nghe nhanh hon, khong cat chu.
- `needs_review`: vuot tran hoac WAV sau encode van dai; xem `pacing.json`.
  Lenh tra exit code 3, nhung van luu cac ban nghe hop le va report.

Neu can, rut gon loi Viet roi sinh lai take, sua timing sau khi xem video, hoac
chon tran khac co chu dich sau khi nghe. Tao `pace_v2` de thu lai; khong ghi de
ban cu. Doi text/timing/voice/selected take thi plan cu se bi tu choi.
Khong sua truc tiep tempo trong report de bo qua buoc nghe.

## Render sau khi da nghe va duyet nen

```powershell
.\run.cmd render --job test_film5_chatgpt --name review_pace_v1 --for-review --background-gain-db -6 --timing-window following-gap --max-tempo 1.4 --pacing pace_v1
```

Render tu choi plan con needs_review. Render doc WAV GOC va ap dung tempo trong
plan truc tiep; khong tang toc ban WAV da tang toc. Cac hieu chinh do sai so encode
van phai nam trong tran tong. Vi du preview 1.2x thi render khong tu nhan them
1.4x thanh 1.68x. Nguong render thap hon tempo da nghe cung bi tu choi.

Lenh render khong tu duyet nhac nen. Buoc nghe nen va xac nhan khong con thoai goc
van nhu truoc. Sau render, package/CapCut dung ten render moi `review_pace_v1`.
Ban dau chi ho tro chon plan qua CLI render; chua tu ap dung qua nut render UI.
