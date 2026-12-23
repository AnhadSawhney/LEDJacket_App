# Review tool: checking beat grids and marking drops

## Start
0. The songs and your answers are in `D:\LEDJacket_Data\LEDJacket_music`. No external drive is needed.
1. In File Explorer, open `LEDJacket_App\music_analyzer\eval` and double-click `start_review.cmd`.
2. A black window opens, and the page follows in your browser once the tool is ready. If it doesn't,
   go to http://127.0.0.1:8765 yourself.

## Stop
Close the black window. Answers are saved each time you press Submit, so you can stop at any song and
carry on another day.

## For each song
1. Pick the grid whose clicks land on the kick: `A` or `B`, `Tab` flips between them.
2. Put the green DROP line on the first kick of the drop. `D` steps through the other guesses,
   `M` sets it where you are, `,` and `.` move it one bar, `G` plays it. `X` means no drop.
3. Press `Enter` to submit, or `S` to skip.

`Space` plays and pauses, and dragging the spectrogram scrubs. The page lists the remaining keys.

## Starting it by hand
In PowerShell, from this folder:

    & "C:\Users\Anhad\Documents-Unsynced\LEDJacket_music_data\venv\Scripts\python.exe" -u beat_review.py

## Where the answers go
`D:\LEDJacket_Data\LEDJacket_music\groundtruth\beat_review_v2.json`, with the final beats per song in
`groundtruth\beat_review_labels\`. New answers do not reach the models by themselves: ask Claude to
retrain with them.

## Songs settled by djay
djay_settle.py settles a disputed song when djay Pro's grid matches one of the two grids on both the beats and the
bars. Those songs leave the list, and their labels say `djay_settled`. Songs you answered are never touched.
`djay_settle.py --undo` takes them all back.

To check them by ear, `djay_check.py` draws 20 random ones that were settled in rekordbox's favour, and `/check` in the
review tool (`start_review.cmd check`) shows them blind: the grids are in random order and unnamed until all are done.

## A hand-picked list
`start_review.cmd picked` (or http://127.0.0.1:8765/picked) shows only the songs in
`groundtruth\beat_review_picked.json`, a list of song ids with a note each. Answers are saved like any other.

# Section editor: correcting djay's song structure

Double-click `start_section_review.cmd` in the same folder, or click "section review" at the top of the drop page.
It lists only the songs whose djay result looks wrong, worst first, and says why each one is there. djay's
sections are already filled in, so you correct them instead of starting from nothing.

1. Step through the changes with `E` and `Q`. `H` plays from 4 seconds before the selected one.
2. Fix what is wrong:
   - **Missing:** press the section's key as it starts: `I` intro, `V` verse, `P` pre-chorus, `C` chorus, `U` buildup,
     `D` drop, `G` groove, `B` break, `N` breakdown, `O` outro. The rest have buttons. It snaps to the nearest bar.
   - **Wrong name:** click its coloured block and pick the type from the list.
   - **Wrong place:** drag its line in the spectrogram, or move it a bar with `,` and `.`.
   - **Shouldn't be there:** select it and press `Del`.
   - **Letters:** two drops with the same music are both A. Different music gets another letter with `L`.
3. Press `Enter` to save, also when nothing was wrong. `S` skips, `Z` undoes, `X` marks a song that can't be labelled.

If the bars are off, `[` and `]` move them a beat, and the Grid list switches to rekordbox's or Beat This!'s beats.
Unsaved edits are kept in the browser when you leave a song.

Answers go to `D:\LEDJacket_Data\LEDJacket_music\groundtruth\section_labels\`, one file per song with every section's start, end,
type and letter, plus the beats and bars. `section_queue.py` rebuilds the list of songs; it never touches the answers.
