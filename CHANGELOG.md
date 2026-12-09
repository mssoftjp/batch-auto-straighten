# Changelog

This project follows [Semantic Versioning](https://semver.org/). User-visible changes are recorded here before a version tag is created.

## 0.20.2 - 2026-12-09

- In Minimize view changes, save photos rotated in quarter turns (portrait photos, for example) without opening Develop, as landscape photos already were. Lightroom sometimes ignores a crop reset sent through Develop, which could stop a batch that straightens adjusted photos again.
- In Show each photo, save the crop and angle in Library first, as Minimize view changes does, and then show the result in Develop. Lightroom sometimes ignored a crop reset sent through Develop, which stopped such a batch partway through. A straightened photo now gets one Batch Auto Straighten history step instead of Reset Crop and Crop Angle, and skipped photos are no longer opened in Develop, except some photos saved through Develop. If the crop or angle changes while a photo is shown, that photo is marked Needs review and the batch stops.
- Photos that cannot be saved this way, such as mirrored photos or photos with Transform edits, still go through Develop. When Lightroom ignores a crop reset or angle there, send it up to four times instead of twice. It is sent again only when the photo is still exactly as it was before. The Straighten slider may briefly show the ignored value first.
- Straighten mirrored (flipped) photos in the right direction with image analysis. They were turned the wrong way, which added to the tilt instead of removing it. The review preview now shows them turning the right way too.
- Center the preview of a portrait photo in the review prompt instead of placing it at the left.
- Before calculating a correction in Develop, wait until Develop shows the photo's own angle, for mirrored photos too. Develop can briefly still show the previous photo's angle, and a mirrored photo could be saved at an angle based on it.
- When the catalog is busy and a save cannot start, mark that photo Needs review and continue. Stop if this happens to two photos in a row.
- In the results, list the photos to check first, name the photo the batch stopped at, and say how many photos were not processed. Details give the reason in plain words; the internal diagnostic is now one short line in the Details tooltip, without the home folder path.
- Before a batch starts, say whether the chosen settings can bring up a prompt during processing. When a photo whose recorded camera level cannot be used is the reference for same-name photos, the prompt says that skipping it skips them too.
- When Show Photo in the recovery dialog cannot select the photo because of the current folder, collection or filter, say so instead of reporting that the save could not be verified.
- The recovery dialog no longer appears when the only difference is that Lightroom wrote the aspect ratio lock as on after leaving it unrecorded. Restore Crop and Angle still needs the recorded value.
- Rename the Adjusted photos choice Reset and Straighten to Straighten Again. Its note and tooltip now say that a crop set by hand is reset. What it does is unchanged.
- Image analysis only is now the default tilt estimation. A tilt estimation choice saved by an earlier version is kept.

## 0.20.0 - 2026-12-06

- Read the recorded camera level from the structure of each maker's metadata instead of a list of camera models. Nikon DSLRs such as the D5, D6, D500, D780, D810 and D850 can now use it.
- In Prefer camera level (experimental) mode, ask before falling back to image analysis when a photo's recorded level cannot be used, instead of switching automatically. Choose Use Image Analysis, Skip, Analyze All Remaining, Skip All Remaining or Stop Batch; All Remaining applies to the current batch only.
- Treat photos taken with the camera pointing up or down as having no usable recorded level instead of applying a misleading angle.
- Show in the Details column why a photo's recorded level was not used (no readable level, camera pointed up or down, or Transform or lens distortion edits), including for photos straightened with image analysis.

## 0.19.0 - 2026-12-06

- Replace the bundled Python image-analysis tool with a native tool built for macOS 26. The 0.18.8 tool could not start on macOS 26. The analysis method and model are unchanged.
- Stop shipping Python, which makes the download much smaller.
- When a bundled tool cannot start on this Mac, stop the batch at the first photo, leave the rest unprocessed and show the reason in the Details column.
- List the components actually bundled in NOTICE and the licenses folder.

## 0.18.8 - 2026-11-22

- Restore aligned Photo, Result, Angle, Method and Details columns in the results table, keeping all photos in one scroll area.
- Remove the separate selected-photo details panel so each explanation stays with its photo.

## 0.18.7 - Unreleased

- Close the progress dialog before showing results so it cannot cover the completed report.
- Replace result pages with one native scrolling list containing every photo and details for the selected entry.

## 0.18.6 - Unreleased

- Prepare incomplete RAW white-balance settings before analysis so Lightroom's deferred initialization does not stop the batch.
- Ignore empty filter and profile defaults while continuing to detect actual Develop edits.
- Display large result sets in pages of 50 photos.

## 0.18.5 - 2026-09-30

Initial public release.

- Batch tilt correction using local image analysis, with optional use of recorded camera-level data and automatic fallback to image analysis.
- Match same-named photos to a selected RAW/DNG or JPEG/HEIF reference, or straighten each photo independently.
- Left and right angle limits that can be linked or set separately, with a choice to review or skip corrections over the limit.
- Skip photos that already have an angle adjustment, or reset their crop before applying a new angle.
- Minimize view changes or show each photo in Develop; optionally update flags, color labels and Quick Collection membership.
- Verify saved crops before continuing, keep completed work when stopped, and review an interrupted adjustment on the next run.
- English and Japanese interface, user guide and offline installation instructions.
- Apple silicon distribution for macOS 26 or later, with local Developer ID signing and notarization workflows for ZIP and DMG packages.
