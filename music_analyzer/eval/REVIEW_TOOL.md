# Review tool: checking beat grids and marking drops

## Start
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
`LEDJacket_music_data\groundtruth\beat_review_v2.json`, with the final beats per song in
`groundtruth\beat_review_labels\`. New answers do not reach the models by themselves: ask Claude to
retrain with them.
