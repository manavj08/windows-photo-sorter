# Project summary

**Claude Photo Sorter + File Organizer**: a local app that sorts photos and videos with Claude, and privately renames and sorts documents, photos and videos across folders or whole drives.

**Stack:** Python 3.9+, standard-library HTTP server, plain HTML/CSS/JS dashboard. Packages: Pillow, pillow-heif, imagehash, PyMuPDF (PDF), python-docx, python-pptx, openpyxl, pytesseract (OCR). No database, no login (local-only on 127.0.0.1).

**Features**
- Photo and video sorter (unchanged): scan, duplicates, Claude labels, folders.
- File organizer: reads PDF, DOCX, PPTX, XLSX, TXT and images (OCR); proposes names and folders; photos, screenshots and videos sorted by year.
- Whole-drive and multi-folder scan with skipping of system, program, project, hidden and cloud-only items; parallel reading; pause, resume, stop.
- Preview with filters, search, edit, bulk tick; background move with progress; undo; CSV export; largest-files report.
- Windows support: `setup.bat`, `start.bat`, native folder dialog, UTF-8 everywhere.

**Roles:** single local user. No accounts, so no demo credentials.

**Quick start (Windows):** `setup.bat`, then `start.bat organizer`.

**Important notes**
- Private: the organizer never sends file content anywhere.
- Nothing moves until approval; Undo restores the last run.
- Edit `organizer_rules.json` to teach it your subjects.
- Duplicates tab: exact copies, keeper choice, delete to Recycle Bin.
- Near-duplicate documents (text comparison). Android phone page: storage report, duplicates, opt-in deletes (needs ADB).
