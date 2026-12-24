# Sync rules

How Steam Beautifier decides which image wins. The sync code and `tests/` follow this page. If they
disagree, this page is right. Change it first when a rule has to change.

An *artwork* is one image of one game, such as its cover. Its file format doesn't matter.

## The basic idea

1. **The latest choice wins.** Each device remembers which image it has for each artwork, and when that
   image was chosen. Each cloud stores the same. The newest one is copied everywhere else.
2. **Choosing an earlier image again is a new choice,** with a new time.
3. **No image is lost on a device.** Before the app replaces or removes a custom image, it keeps a copy in
   `replaced_artwork`, unless the same image is already there. It also keeps a copy before an upload replaces
   an image in a cloud that this device never had.

## What counts as a choice

4. If the file differs from what the device remembers, the user chose it after the last sync, whatever date it
   has. A copied file can keep its old date, so it counts as chosen when it was last changed or created here,
   whichever is later. If that was before the last sync, the time isn't known, and it counts as chosen now.
5. An image that is put into the cloud folder without the app counts as a new choice, whatever date it has.
   Deleting one there has no effect: a device that still has it uploads it again. Images have to be removed on
   a device.
6. Steam is running during the sync. A choice made meanwhile is never overwritten.

## Images that were never synced

7. If a device has an image that the app never synced, it counts as chosen when the file was last changed. When
   it was created here doesn't matter, because that is also new for old images that were copied to this device.
   If the cloud has a different image, the newer one wins, and the device keeps a copy of the other one. If no
   cloud has the artwork, the device's image is uploaded. It is left alone while
   one of the clouds can't be checked, unless another cloud has a newer one. If exactly this image was removed
   on another device, it is removed here as well, whatever date it has. The same applies to the images of a
   non-Steam game that was renamed, because the clouds store them by name.
8. Art that the app fetched from SteamGridDB only fills gaps. Any custom image replaces it. If the user picks
   such an image for another artwork, or edits it, it is a normal choice. Versions up to 1.2.1 didn't mark this
   art. An image of a Steam game that looks like it loses against any other custom image and against a removal,
   as long as it was never synced or only an older version uploaded it.

## Removed images

9. An image that the user removes on one device is removed everywhere, including the clouds. Every device keeps
   a copy of it, also the one where it was removed. Removing is a weak choice: any image that was chosen after
   the removed one wins against it.
10. Only an image that the app knows can be removed. The app assumes that Steam was reinstalled, and downloads
    everything again, if
    - the `grid` folder is gone or is in another place,
    - more than 10 images and more than half of them are missing, or
    - all of them are missing and they belonged to more than two games.
11. If the user copies an old version of the `grid` folder back, rule 4 applies: the old images are the new
    choice and replace the newer ones everywhere.

## Problems

12. If a cloud can't be reached, or a single image can't be read, the app changes nothing it isn't sure about,
    says so, and tries again next time.
13. A cloud that is behind, was restored from a backup, or was switched off for a while gets the newest images
    again. That follows from rule 1, so there is no special case for it.
14. A wrong address, account or password never makes a device forget what it knows. What a device remembers
    doesn't depend on the cloud. It isn't mistaken for an empty cloud either, so nothing is recorded or uploaded.
15. The time always comes from the clock of the cloud, so a wrong clock on a device makes no difference.

## Known limits

- Choosing exactly the image that is already there isn't a new choice, as nothing changes.
- All devices need this version of the app. Older versions don't know about removed images and bring them back.
- If two devices sync at exactly the same time, one can overwrite the list of the other one. Images that were
  uploaded at that moment then count as chosen when they were uploaded.
- If a file with an old date is copied over an existing one, Windows doesn't record when that happened. If the
  device also wasn't synced since that old date, the image counts as chosen on that date.
- An image that the user chose can look like art that version 1.2.1 fetched. It then loses on the first sync, but
  the device keeps a copy.
- If several non-Steam games have the same name, only the artwork of one of them is synced.
