# Training both models offline

Works without internet and without an external drive: the songs are on D:, inside the laptop.

## Start
1. Plug the laptop in and keep the lid open. Closing the lid puts the laptop to sleep.
2. In File Explorer, open `LEDJacket_App\music_analyzer\model` and double-click `train_offline.cmd`.
3. Leave the black window open. After a few minutes of loading it shows the percentage done and the time left.

It trains the beat detector first, then the tension and release model. When both are done, the window says so.

## Stop or carry on
Close the window whenever you need to. Double-click `train_offline.cmd` again and it carries on from the last save, which is
at most a few minutes old. The same goes for sleep, a crash or an empty battery.

## If the drive stops responding
This is only for a library on a USB drive. On D: the watchdog just checks that the files can be read.

The watchdog checks the drive every 15 seconds. When the drive stops answering, it restarts the drive's USB adapter and mounts it
again, up to five times. The window tells you what is going on.
- **While songs are loading**, the load starts over once the drive is back.
- **While training**, nothing is lost: the songs are already in memory and the saves are on C:. The drive is needed again when the
  second model starts loading.
- **If it asks you to**, unplug the drive, wait 10 seconds and plug it in again, in another port if you can. It carries on by itself.
- **If Windows offers to format the drive, say no.**

## Good to know
- Plugged in, expect about an hour and a half for both. On battery the graphics card runs much slower and the battery drains
  quickly. Some seat outlets give less power than the laptop needs: if the battery still falls while plugged in, stop and carry on later.
- It is heavy work: the fans will be loud and the laptop hot, so keep the vents clear.
- Close games and other heavy programs. It needs about 14 GB of memory.
- If it reports an error, start it again. If the error comes back, keep the window's text for Claude.

## Afterwards
Get online and tell Claude the training is done. The new models still have to be tested against the current ones,
and only go into the phone app if they win. Nothing changes in the app until then.

The finished models are copied to `D:\LEDJacket_Data\LEDJacket_music\models` (`beat_v4`, `tension_v11`). The saves and logs are on C:, in
`LEDJacket_music_data\training_runs`.
