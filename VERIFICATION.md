# Verification

Environment: Linux, Python 3.12, Tesseract 5.3 installed. **Not Windows.**

## Verified
- `python -m unittest discover -s tests`: 20 tests pass. They cover name safety and path-escape rejection, type/subject detection (including OCR noise on a certificate), scan changes nothing, only ticked files move, edit validation, undo, stop during move then undo, system folder and same-destination refusal, folder skipping (program folders, code projects, `Windows`, `node_modules`, hidden), nested source merging, cloud-only flag logic, photos/screenshots/videos sorting by year, size limit, options off, largest-files report, the multi-process path (120 files), partial scan after Stop, and stop while finding.
- All Python files compile; `organizer.js` passes `node --check`.
- End-to-end over HTTP with the three real example files in two folders (one containing a `Windows` folder): scan job, paging, type filter, search, bulk untick, apply job, undo job, foreign-Origin 403, bad source 400, reveal limited to listed files. Resulting names match the examples in the README.

## Not verified
- `setup.bat`, `start.bat`, PowerShell folder dialog, `winget` commands, drive listing (`ctypes`) and worker processes under Windows `spawn`.
- Real OneDrive cloud-only files, junctions and hidden/system attributes (only the flag logic was tested).
- `organizer.html` was syntax-checked, never opened in a real browser.
- Real DOCX, PPTX, XLSX files; HEIC photos.
- Speed and memory on a whole drive (100,000+ files).
- macOS, and the photo-sorting pipeline (scan, duplicates, `claude -p`, apply) after the UTF-8 edits.

## Manual checks on Windows
1. `setup.bat`, then `start.bat organizer`.
2. Click a drive button on a small test drive or a folder with about 50 mixed files. Scan, filter, tick a few, move, check `move_log.csv`, then Undo.
3. Try Pause and Stop during a scan and during a move.
4. `.venv\Scripts\python -m unittest discover -s tests -v`.

## Known limits
Rule-based guesses can be wrong on unusual titles (that is what the preview is for). Scanned files need Tesseract. Legacy `.doc/.ppt/.xls` are matched by file name only. Photos are sorted by year, not by content.
