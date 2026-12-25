# Changelog

## Phase 1: Windows support and document organizer
- Added `scripts/organizer.py`, API `/api/org/*`, `dashboard/organizer.*`, `organizer_rules.json`.
- Added `setup.bat`, `start.bat`; Windows folder picker (PowerShell dialog, tkinter fallback elsewhere).
- UTF-8 for all JSON/CSV/log files and subprocess output; ffmpeg hint for Windows.
- Added `tests/test_organizer.py` (12 tests).
- New dependencies: pymupdf, python-docx, python-pptx, openpyxl, pytesseract.
- Photo sorter behavior is unchanged on Mac/Linux.

## Phase 2: whole drives and many folders
- Scan several folders or whole drives at once; nested choices are merged.
- Skips system, program, code-project and hidden folders, cloud-only OneDrive files, tiny images; counts and reports them.
- Photos, screenshots and videos sorted by kind and year (EXIF taken date for photos).
- Parallel reading (spawned worker processes), pause / resume / stop, partial plans.
- Plan kept in memory with paging, filters, search and bulk tick (handles very large plans).
- Apply and undo run as background jobs with progress and can be stopped; stopped runs stay undoable.
- Largest-files report, skipped report, drive buttons, cross-drive warning.
- API: `/api/org/{scan,apply,undo,pause,stop,set,edit,items,large,drives,state}`; `/api/org/apply` and `/api/org/edit` changed shape.
- Tests: 20.

## Phase 3: duplicates
- New **Duplicates** tab: finds exact copies (same size, then same start/end, then same SHA-256) across all scanned files.
- Each set shows the kept copy and the original path of every copy; Open location, Delete (Del key too), Keep this one instead, Delete all extra copies.
- Deletes go to the Recycle Bin (send2trash) after a confirmation; OneDrive files get an extra warning and the server refuses unless it was acknowledged. The kept copy can't be deleted, and nothing is deleted if the kept copy is missing.
- No duplicates folder: extra copies are unticked, so the sorted folders hold only the kept copy.
- API: `/api/org/dups`, `/dups/find`, `/dups/keeper`, `/dups/delete`, `/dups/delete-extras`, `/dups/reveal`.
- Near copies: after exact copies, documents (PDF, Word, PowerPoint, Excel, text) whose text is 85% or more the same are grouped too, marked "Near copies" with the percentage. Compares the first ~6000 characters; scanned files without text and files already in an exact set are skipped.
- Tests: 26.

## Phase 4: Android phone
- New page `phone.html` (link on the organizer page): scans over ADB (USB debugging) DCIM, Pictures, Movies, Download, Documents, Music, WhatsApp, Android/media, Telegram, Snapchat.
- Storage report: used/free, biggest folders, leftovers from uninstalled apps (when Android lets ADB list `Android/data` and `Android/obb`), largest files.
- Exact duplicates on the phone (size, then SHA-256 computed on the phone). The camera's own copy (DCIM) is kept by default.
- Phone deletes are opt-in and permanent: off until you tick the box and confirm; before each delete the file is re-checked against the kept copy; the kept copy can't be deleted.
- `scripts/phone.py`, API `/api/phone/*`, `tests/test_phone.py` (6 tests, using a pretend phone). Tests: 32.
- Not tested with a real phone or a real ADB. iPhone: import photos to the PC first, then scan that folder.
