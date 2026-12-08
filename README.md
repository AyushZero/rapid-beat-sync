# Beat Sync

Beat Sync is a separate native desktop workspace in the same application folder. It creates cuts timed to music from photos, video clips, or a saved Rapid Batch project. It runs offline and does not alter source media or Rapid Batch projects.

## Start

Double-click **`launch-beat-sync.bat`**, or use **Import / add → Open Beat Sync workspace** inside Rapid Batch. On another installation, run `setup.bat` again to install the added NumPy dependency.

## Quick workflow

1. **Load music.** Choose a song or an audio/video file containing the soundtrack. Wait for the waveform to load.
2. **Mark the beats.** Use **Detect beats** for editable suggestions, press **B** or **Tap beat** while listening, or create a steady **BPM grid**. You can combine detection and manual corrections.
3. **Add media.** Select exported photos/videos using **Add media**, or choose **Import Rapid project** to bring in the included items with their crop, rotation, zoom, trim and selected-frame decisions. Imported media appends to the sequence. If importing into an empty sequence, the output resolution follows the Rapid project.
4. **Arrange.** Drag the sequence list or use the arrow buttons. Set **Beats per clip** to hold a photo/video across multiple beat intervals. **Apply beat span to all** applies that count to the whole sequence. Enable **Repeat sequence** to fill the selected music range.
5. **Preview**, adjust the music start/end and output resolution/FPS, then **Export MP4**.

The first interval begins at Music start. Each marker is an interval boundary, and Music end is the last boundary. An initial partial interval before the first beat is intentional; set Music start to the first desired beat if you want to omit it. Without enough media or Repeat enabled, export ends after the last assigned clip. The soundtrack preview still plays the full selected range so you can continue tapping markers.

## Editing beats

| Action | Control |
|---|---|
| Play / pause | Space or Play / pause |
| Tap/add marker at playhead | B or Tap beat |
| Seek | Click waveform |
| Add marker at a precise location | Double-click waveform |
| Select/move a marker | Click/drag its vertical line |
| Edit selected marker numerically | Selected (s) field |
| Remove selected marker | Delete or right-click the marker |
| Zoom waveform | Wheel over waveform or Zoom slider |
| Pan waveform | Scrollbar below waveform |
| Step playhead one output frame | Left / Right |
| Undo / redo | Ctrl+Z / Ctrl+Shift+Z |
| Save | Ctrl+S |

Input fields retain normal typing shortcuts. Click the waveform or preview to use playback/tap shortcuts. Marker positions are shown in source-music seconds, while output begins at the selected Music start. Markers closer than 10 ms are merged; markers rounding to the same output frame do not create empty clips.

**Detect beats** replaces the marker list, with Undo available. Sensitivity controls the onset threshold; increase it for more candidates. The detector uses spectral changes and adaptive local thresholds. It suggests transients, which may include vocals, percussion subdivisions or non-beat sounds. Its BPM estimate is only a guide; it is not a trained musical downbeat tracker. Use your ears, move markers, delete extras, or replace the list with a BPM grid when necessary. The BPM grid's offset specifies a beat's position in the music; the grid extends forward and backward through the track from that phase.

## Video behavior

**Original speed · trim / hold** is the default, as requested. A long source segment is trimmed to the assigned interval; a shorter segment holds its last frame until the next cut. Set source in/out in the sidebar to select the footage to use. Repeated items reuse the same source segment.

**Fit whole clip · change speed** is optional per clip. It retimes the selected source range to the assigned duration. Extreme speed factors can preview less smoothly depending on Qt and the codec, but export uses FFmpeg timestamps.

To use a finished Rapid Batch montage, add its MP4, select it, and choose **Split selected video at scene cuts**. This detects hard-cut candidates and turns scenes into independently timed clips. It is heuristic: subtle cuts can be missed and abrupt flashes can be mistaken for cuts. Use Undo to restore the unsplit video, and adjust each scene's source in/out if needed. It does not recover the original Rapid Batch project from an MP4. Importing the original project gives more precise item boundaries and preserves the original editing decisions.

Original video audio is muted in this workspace. The chosen music is the sole soundtrack in preview and export. Rapid Batch's original batch/montage tools remain available when original audio mixing is needed.

## Crop, save and export

The preview supports drag repositioning, wheel zoom, Rotate 90° and Toggle fit/fill. Crop gestures pause playback so the image cannot change underneath the adjustment. The selected clip follows the timeline preview.

Projects use separate **`.beat.json`** files. Automatic recovery is saved to `.state/beat-sync.recovery.json`; this is separate from Rapid Batch recovery. Named projects save after edits as well. Loading a different soundtrack resets its timeline/markers and undo history while retaining the media sequence. Save separate named projects to keep alternate versions. Undo/redo covers markers, order, timing, crop and output settings during the current session.

Export creates H.264/yuv420p MP4 with AAC music. Every cut boundary is rounded from its absolute music time to the nearest output frame; durations are then calculated from adjacent boundaries. This avoids accumulating per-photo rounding drift. Cuts can differ from the marker by up to half a frame. Silent video segments are encoded first, then concatenated with one continuous audio encode so separate AAC segment padding does not shift the cuts.

Exports run in the background with cancellation and progress after each segment. Existing destinations are not overwritten. Temporary files are removed after normal completion or cancellation. FFmpeg tasks can be cancelled; photo decoding/rendering and metadata probing finish their current operation before cancellation is observed. Audio analysis supports the first hour of a track; the UI reports when this limit is reached. Preview images are cached with bounded memory, but long analysis and export still need temporary disk space.

## Demo and validation

Run `python scripts/generate_beat_samples.py` to generate a synthetic rhythm track, colored photos, a video and `sample-media/beat-demo/demo.beat.json`. Open the project in Beat Sync. In this workspace, a demo export is available at `sample-output/beat-demo.mp4` (540×960, 8 seconds, music included).

Tests exercise synthetic beat/silence detection, marker normalization, BPM grids, globally quantized timing, multi-beat spans, repeats, project persistence, scene-cut detection, real MP4 frame counts, original-speed trim/hold versus speed-fit, cancellation, project import, undo/redo, waveform loading, audio playback and keyboard tapping. The app was launched and visually inspected with the generated demo.

Detection accuracy on your actual songs, long/VFR phone montages, extreme playback rates and hardware-specific codec performance have not been validated. This workspace is a beat-aligned assembly tool, not a multi-track editor or an automatic guarantee of musical phrasing.
