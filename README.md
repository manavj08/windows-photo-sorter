> **Note:** Extended for Windows whole-drive document/media organization, duplicate detection, and Android ADB inspection from upstream [`kairothq/claude-photo-sorter`](https://github.com/kairothq/claude-photo-sorter). See [`PROJECT_SUMMARY.md`](PROJECT_SUMMARY.md) and [`CHANGELOG.md`](CHANGELOG.md) for custom Phase 1–4 additions.

# Claude photo sorter

Point Claude at your camera roll. It looks at every photo and video, sorts them into folders, finds your duplicates, and you watch it happen on a live dashboard on your own laptop.

![The dashboard sorting a camera roll](docs/preview.gif)

<sub>The demo above uses drawn placeholder images, not real photos.</sub>

- **Sorts photos and videos** into folders like Selfies, Food, Travel, Screenshots, Talking heads and Screen recordings. Use the standard folders or make your own.
- **Finds duplicates**: identical copies, burst shots and re-saved screenshots go to a `_Review` folder, with a list of which copy was kept.
- **Never touches your originals.** It only reads them and makes sorted copies. On a Mac the copies take no extra space.
- **Runs on your computer.** Your photos are not uploaded anywhere.

## Start here (no coding needed)

You need a Mac and a Claude plan. Windows and Linux work too, with a few less conveniences.

**1. Install Claude Code** from [claude.com/claude-code](https://claude.com/claude-code). Then open the **Terminal** app (press `⌘ Space`, type *Terminal*, press Enter), type `claude` and press Enter.

**2. Paste this to Claude:**

```
Set up and open https://github.com/kairothq/claude-photo-sorter
```

Claude downloads it, sets it up and opens the dashboard in your browser.

**3. In the dashboard:**

1. **Choose folder**: pick the folder with your photos (a Google Photos or Apple Photos export, or any folder).
2. Pick where the sorted copies should go. The default is right next to your photos.
3. Press **Start sorting**.

It shows how long it usually takes, then sorts on its own while you watch every photo fly into its folder. About 4 minutes for 1,000 photos.

<details>
<summary>Don't have your photos on your computer yet?</summary>

- **Google Photos:** go to [takeout.google.com](https://takeout.google.com), select only Google Photos, download, and unzip everything into one folder.
- **iPhone or Apple Photos:** in Photos on your Mac, select all, then File > Export > Export Unmodified Originals, into a new folder.
</details>

## Using it again

The dashboard lives at **http://127.0.0.1:8765** while it's running. To open it again later, either:

- double-click **Open Photo Sorter.command** in the `claude-photo-sorter` folder (it's in your home folder), or
- tell Claude "open my photo sorter".

Press **New sort** to sort a different folder, or send the copies somewhere else.

## The dashboard

| | |
|---|---|
| **Sort with Claude** | Before sorting: asks for anything missing, then starts. After sorting: replays the animation (good for screen recording). Add `?d=20` to the address for a slower take. |
| **New sort** | Pick a new photos folder and a new place for the copies. |
| **Advanced** (in the setup card) | See the folders that will be made, remove any, or press **+** to add your own. Choose Claude or Jev. Try 200 photos first. |
| **Click a folder** | Browse everything in it. Click a photo to see it full size, flip with the arrow keys, and **Move to** another folder if it's wrong. |
| **Edit folders** | Rename folders and describe what goes in each. |
| **Open sorted folder** | Opens the result in Finder. |
| ☀ / ☾ | Light or dark. |

Want a look without your own photos? Run `./start.sh --demo`.

## Windows

1. Install Python 3.9+ from python.org (tick **Add python.exe to PATH**).
2. Double-click `setup.bat` once. It creates `.venv\` and installs the packages.
3. Double-click `start.bat` (photo sorter), or run `start.bat organizer` (document organizer). `start.bat demo` shows the demo.

Optional installs, run in PowerShell:

```powershell
winget install ffmpeg                    # video previews
winget install UB-Mannheim.TesseractOCR  # reads scanned PDFs and images (document organizer)
```

**Choose folder** opens the normal Windows folder dialog. File reading and writing is UTF-8, so names with accents, emoji or other scripts work. Mac and Linux keep using `setup.sh` / `start.sh`.

## File organizer (private)

Open it from the **Document organizer** button, or `http://127.0.0.1:8765/organizer.html` (`start.bat organizer` on Windows).

It scans folders or **whole drives**, reads the title and first pages of documents, proposes a clean name and a folder, and **moves nothing until you approve the list**. Everything is read on your computer. Nothing goes to Claude or any server.

```mermaid
flowchart LR
  A[Pick drives / folders] --> B[Find files, skip system and app folders]
  B --> C[Read titles and text locally, in parallel]
  C --> D[Preview list: filter, edit, tick]
  D -->|approve| E[Move and rename, pausable]
  E --> F[move_log.csv + Undo]
```

| Before | After |
|---|---|
| `Assignment_No__05_CCA_2026-27_For_Students.pdf` | `Documents/College/Cloud Computing/Assignments/Assignment 5 Cloud Computing.pdf` |
| `Unit-2.pdf` | `Documents/College/Cloud Computing/Notes/Unit 2 Notes Cloud Computing.pdf` |
| `Certificate.png` | `Documents/Certificates/Certificate of CII - Foundational Course on Applied Machine Learning and AI.png` |
| `IMG_0412.jpg` (camera photo) | `Images/Photos/2021/IMG_0412.jpg` |
| `Screen Recording 2026-01-02.mp4` | `Videos/Screen Recordings/Screen Recording 2026-01-02.mp4` |

**Steps**

1. Click a drive button (for example `C:\`) or add folders. Add as many as you like. Pick the destination, or leave it blank (a drive gets `<drive>\Organized`).
2. Press **Scan and build the list**. You can **Pause**, **Resume** or **Stop** (Stop keeps what was read so far).
3. Review: filter by type, match level, ticked or not; search; edit any name or folder; **Tick all shown / Untick all shown** applies to the current filter (for example untick all Videos). Low-confidence files are unticked and proposed for `_Review`.
4. Press **Move approved files**. Files are moved (not copied). Progress shows, and you can pause or stop. Every move is written to `move_log.csv` in the destination.
5. **Undo last run** puts every file back and removes the folders that run created. Undo also works after a stopped run.

**Other tabs:** **Largest files** lists the 100 biggest files found (any type), which shows what is using the space. **Skipped** explains what was left alone and why.

**What a whole-drive scan skips, on purpose**

- Windows, Program Files, ProgramData, AppData, Recycle Bin, System Volume Information, `node_modules`, caches, temp, hidden folders, shortcuts/junctions.
- **Program folders** (any folder holding `.dll`, `.sys`, `.jar`, `.so`, `.msi` files, or 5 or more `.exe`) and **code projects** (folders with `package.json`, `requirements.txt`, `pyproject.toml`, `pom.xml`, `.sln`, ...). Moving files out of these could break the program or project. A folder you pick yourself is never treated as one.
- **OneDrive files that are "online-only"**: reading them would download them. Right-click the folder in File Explorer and choose **Always keep on this device** to include them.
- Images under the size limit (default 30 KB) and tiny images, which are mostly icons.
- Folders Windows won't let the app open (counted and listed under Skipped).

**How it decides**

- Type: keyword rules (assignment, notes, exam, practical, syllabus, certificate, finance, resume, ID). No match goes to `_Review`.
- Subject: a `Subject:` line wins; otherwise keywords from `organizer_rules.json` are counted. **Edit `organizer_rules.json` to add your own subjects.**
- Name: assignment/unit/chapter/practical number plus subject, or the document title. Certificates use the issuer (for example CII) and the course name.
- Photos, screenshots and videos are not renamed. They are sorted by kind and year (the taken date for photos, the modified date for videos). Photos are not sorted by what is in them. For that, use the photo sorter (Claude).
- Old `.doc`, `.ppt`, `.xls` files can't be read, so they are matched by file name only.

**Speed:** files are read by up to 4 worker processes. Documents take a fraction of a second each; OCR of images is the slow part (about 1 to 2 seconds per image). Expect minutes per 10,000 documents, longer for many images. Use the options to turn photos and videos off for a faster document-only pass.

**Safety:** only ticked files move; destination folders can't escape the destination root; names are made Windows-safe; clashes get `(2)`; system folders are refused; the API only accepts requests from the dashboard page itself. Files in a OneDrive-synced folder also change online when moved. If the destination is on another drive, moving copies then deletes each file (slower, needs free space), and the page warns you.

**Not yet included:** the duplicates page with delete, and phone scanning (planned next).

**Troubleshooting**

| Problem | Fix |
|---|---|
| "OCR not installed" | `winget install UB-Mannheim.TesseractOCR`, then restart `start.bat`. |
| Scanned PDF or image goes to `_Review` | It has no readable text. Rename it by hand in the table. |
| `python` not found | Reinstall Python and tick **Add python.exe to PATH**. |
| Scan seems stuck on "Finding files" | Large drives take a while to list. Use Pause or Stop. |
| Many "could not open" folders | Normal for other users' folders. Run as yourself, not as administrator. |
| Wrong subject | Add its keywords to `organizer_rules.json`, scan again. |
| Port 8765 busy | `set PORT=8800` then `start.bat`. |

Tests: `.venv\Scripts\python -m unittest discover -s tests -v`

## How it works

1. **Scan**: makes a small preview of every file and a fingerprint to spot copies. Your originals are only read.
2. **Duplicates**: compares fingerprints, plus a pixel check for screenshots so similar app screens aren't mistaken for copies.
3. **Labels**: runs Claude Code in the background (`claude -p`), four at a time, each looking at about 90 previews and picking a folder for each. This uses your Claude plan and needs no API key.
4. **Folders**: copies each file into its folder, and duplicates into `_Review/duplicates`. Writes `sorted.csv` and `duplicates.csv`.

### Claude or Jev?

| | Claude (default) | Jev (Advanced, optional) |
|---|---|---|
| What | Claude Code reads contact sheets of 30 previews | [TypeSafe's](https://typesafe.ai) Jev 1.14 image model, one question per file |
| Cost | Included in your Claude plan | Billed per file, about 980 tokens each. Shows an estimate and asks first |
| Speed | About a minute per 1,000 files | About 75 seconds per 1,000 files |
| Setup | Nothing | Put `JEV_KEY=your-key` in a `.env` file in this folder |

## Privacy

- The dashboard only listens on `127.0.0.1`, so nothing else on your network can reach it.
- Previews, labels and the file list stay in `dashboard/data/` and `work/`, which are never committed.
- With Claude, the small previews are read by Claude Code the same way as anything else you share with it. With Jev, a 280px preview of each file goes to TypeSafe's API. Originals never leave your computer.

## Running it by hand

```bash
./setup.sh          # once: Python packages into .venv/
./start.sh          # opens http://127.0.0.1:8765
```

Every step is also a script in `scripts/` (`scan.py`, `dupes.py`, `label_claude.py`, `label_jev.py`, `apply.py`). Agents read `CLAUDE.md` (or `AGENTS.md`) for the full playbook. Needs Python 3.9+, and ffmpeg for video previews (`brew install ffmpeg` on a Mac, `winget install ffmpeg` on Windows).

## License

MIT
