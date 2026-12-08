# Rapid Beat Sync

## Start fresh

Use **New project** (or **Ctrl+N**) to start an empty workspace. New media belongs only to that new workspace. Adding files/folders appends to the current workspace; it does not implicitly reset it.

Before resetting, named work is saved to its existing project file. Unnamed work is saved as a uniquely named file under **`.state/projects/`**; the status bar shows its full path. Use Open to return to it. The app waits for that save to succeed; a save error leaves the current work open. Sources are never moved or deleted. Active exports/scans/removal operations must finish or be cancelled first.

A standalone native Windows editor for cuts timed to music. Detect beat suggestions, tap or edit markers, import photos/videos or Rapid Batch crop decisions, and export an MP4. Originals stay unchanged. There are no accounts, watermarks or runtime network requests.

## Workflow

1. **Load music**, then Detect beats, tap **B**, or create a BPM grid. Detection is an editable onset heuristic, not a guarantee of musical beats.
2. **Add media** or **Import Rapid project** (`.rapid.json`). Included crop, rotation, zoom, trim and selected-frame decisions are copied into this project; the original project is not modified.
3. New projects **auto-fill unlocked intervals**. Videos are matched globally to intervals using SciPy's rectangular minimum-cost assignment solver, minimizing total absolute duration error. Even short intervals prefer videos. Unused images follow in import order once videos are exhausted.
4. Choose a **Beat interval** to inspect ranked **Recommended** sources. Entries show source length, interval length and trimming/holding required. **Use selected match + lock** makes a manual assignment. Uncheck its lock to return it to automatic matching. Locked sources are reserved. Reordering the media pool changes image fallback priority.
5. Adjust interval beat spans, source in/out and composition. **Original speed · trim / hold** is the default; **Fit whole clip · change speed** is optional. Split an imported rendered video at detected scene cuts when useful.
6. Enable **Allow automatic media reuse** only when desired. Once the unused pool is exhausted, reuse chooses the closest video, or cycles images if no videos exist. Without sources, intervals remain visibly **UNASSIGNED**. Export reports the number that need assigning instead of silently removing them.
7. Preview and **Export MP4**. Global frame-boundary rounding avoids accumulating per-cut rounding errors; the soundtrack is encoded continuously. The selected music is the soundtrack; source video audio is muted.

## Keyboard and waveform

Space plays/pauses; B taps a beat; Left/Right step one output frame; Delete removes the selected beat; Ctrl+Z / Ctrl+Shift+Z undo/redo; Ctrl+S saves. Typing controls keep their normal keys. Click the waveform to seek, double-click to add a marker, drag a marker to move it, and use the wheel/zoom control and scrollbar to inspect timing.

## Projects, migration and recovery

Version 2 `.beat.json` stores a media pool (`clips`), interval source assignments, beat spans, locks, auto-fill and reuse settings. The retained `clips` key preserves import compatibility; it is not the assignment order. The music range and markers define globally rounded intervals.

Version 1 projects load with their existing order/spans **locked** and auto-fill **off**. Opening an old project cannot rearrange it. Its original repeat behavior and coverage are preserved; turn auto-fill on deliberately to fill remaining soundtrack intervals. Saving writes version 2. Recovery lives in `.state/beat-sync.recovery.json`; explicit named saves and recovery are serialized in the background. Keep backups of projects before exchanging them with older software.

The previous Rapid Batch `launch-beat-sync.bat` forwards to this app when these repositories are adjacent. This app does not import Rapid Batch's Python package and can be installed alone.

Exports run in background with cancellation. Video seeking and decoding depend on installed codecs/Qt support; final rendering uses FFmpeg. Existing output files are protected. Temporary render segments need free disk space.

## Windows setup

1. Install 64-bit Python 3.11 or newer, with Python or the `py` launcher on PATH.
2. Run `setup.bat`. It creates this app's own `.venv` and installs `requirements.txt`.
3. Provide **both FFmpeg and FFprobe** on PATH or in `tools/`. `FFMPEG` and `FFPROBE` environment variables override detection. `imageio-ffmpeg` provides an FFmpeg fallback, but not FFprobe. See [tools/README.md](tools/README.md) for installation and third-party notices.
4. Run `launch.bat`. An optional project/catalog path can be passed to the launcher.

The application runs offline after installation. Initial package installation needs internet or predownloaded Windows-compatible wheels: `.venv\Scripts\python.exe -m pip install --no-index --find-links WHEEL_FOLDER -r requirements.txt`. No sibling app or parent virtual environment is required. Each repository has its own internal helpers; ordinary media files and documented project imports connect the tools.

## Tests and generated examples

Run `test.bat` or `.venv\Scripts\python.exe -m pytest -q`. Generate synthetic media using `.venv\Scripts\python.exe scripts/generate_samples.py`. Run `.venv\Scripts\python.exe scripts/validate_local.py` for desktop captures and measured 1,000-item workloads. Generated files go in ignored `sample-media/` and `sample-output/` directories. See [VALIDATION.md](VALIDATION.md) for actual results and limits.

Native multimedia UI tests run in fresh processes to avoid a Windows Qt backend lifetime crash between tests. Assertions are executed, not skipped. Dependencies, FFmpeg binaries, user media, saved projects/catalogs, recovery files and exports are deliberately not tracked.

## License

Application code is [MIT licensed](LICENSE). Third-party packages and external executables retain their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
