# Changelog

## Unreleased

- **Access: a page in `post_pages` written with `https://` or `http://` is that page only.** The scheme was left out of the comparison, so `https://bench.example.org` also named the page without encryption. **A bench that is opened with a scheme other than the one listed is refused now**, so list the address as the browser shows it. A page written without a scheme (`bench.example.org`) stands for both, as before.

## 0.5.1

Two small gaps left in 0.5.0. Each has a test that fails on 0.5.0.

- **The freshness check follows `from .import helper` in a file that the running Python cannot parse.** Without a space after the dot the line was passed over, and a picture stayed "current" after `helper.py` changed.
- **Access: the usual port in `post_pages` changes nothing.** A browser leaves `:443` out for `https` and `:80` for `http`, so a page listed with it was refused.

## 0.5.0

Places where the package said "current", "held" or "green" and it was not so. Each has a test that fails on 0.4.6.

- **The freshness check follows every way of writing an import.** It read imports line by line, so `import os, helper`, an import inside `try:`, a folder's module (`from sub.part import x`) and a list with a comment in it were missed, and a picture stayed "current" after that file changed. The files are now parsed, and one that the running Python cannot parse is read line by line. **Every picture whose sources grow by this reads as stale once.**
- **`import_closure` raises `FileNotFoundError` when the builder has no file.** With its name misspelt it returned no files, and a fingerprint of no files never changes.
- **The ledger logs a part that changed shape.** A pulled corner, a mirror image or a stretch along one axis keeps the number of corners, and was logged as a small move or not at all. Such a part is now `"what": "reshaped"`, with `off_mm`, the furthest a corner lies from the best rigid move.
- **The ledger logs what the pipeline does after its last step**, as `after <step>`. No step followed it, so nothing looked. A pipeline that returns copies in a new dict is followed too.
- **`apply_cuts` no longer overwrites a part with a cut piece.** With a part called "bar_2" on the page, the second piece of "bar" replaced it. The piece now takes the next free number.
- **`apply_cuts` keeps all of an outline that crosses itself.** One half of a bow tie was dropped. Every place the line goes round is kept, as a drawing program fills it, so a star drawn in one line keeps its middle.
- **A board row with one number missing is unknown.** A bar that takes the largest of several passed over it and read green.
- **Two processes cannot hold the rebuild lock at once.** Both could read it as free before either wrote its name. On Windows, which has no `fcntl`, that is still possible.
- **What a stopped repair left behind is tried again.** The watcher recorded it as failed and left it alone until a source changed. A repair counts as stopped when it raises the new `watch.Stopped`, or when a hold is on as it ends.
- **Access: `post_devices` without `post_from` is refused at the start, and an empty list names nobody.** An empty text means the same as an empty list, and an empty name in a list is left out.
- **Access: a post from a page of another website is refused** when `post_from` is set. A site open in the reviewer's browser could post to the bench in their name, also by pointing its own name at the bench. A page is taken for the bench's own when its address is this machine's, a Tailscale address, a `.ts.net` name or a name without a dot, and is the one the request is for. **Behind any other name, or a proxy that changes the `Host` header without `X-Forwarded-Host`, list the bench's address in the new setting `post_pages`**, or its own page is refused. Without `post_from` nothing is checked, as before.
- **A reply with `mark=False` no longer shows the circle as removed material** where it stuck out past the model, and leaves no gap in the material that was removed.
- **A part's long axis is measured on its surface.** Corners crowd where a mesh is finely detailed, and a rod with a fine collar had its long axis across it. Each axis now points to the side where the part reaches further out, so it turns with the part. `spread` in `stages.json` is measured on the surface too, so its numbers are smaller (a 40 x 24 x 16 box read 20, 12, 8 and reads 13.6, 8.9, 6.5).

## 0.4.6

- **Fix: a rebuild step that runs past its timeout no longer leaves its job running or stops the watcher.** The step's process group was ended with SIGKILL at once. A step run under a job queue (`run_step(prefix=...)`) has its real job in another session, which only the queue can end, so the job ran on, held the output pipe open, and the watcher waited for it with no limit. The group now gets SIGTERM and `grace` seconds first (`STOP_GRACE_S`, 45), then SIGKILL, and the output is read for at most `READ_GRACE_S` (5) after that. The error says that the step did not finish in its time, where it gave exit code -9.

## 0.4.5

- **Fix: a move made while the parts are slid together is recorded in the right place.** With the "apart" slider below 100% the ghost was drawn away from its part by the slider's distance, and `centre_after` had the same error.
- **Fix: a marked spot is recorded on the part that was marked.** When another part had been picked up first and left untouched, the submission named that part and called itself a move. A mark is also cleared when another stage is opened, because it was sent under the new stage with the old coordinates, and it now goes with its part when the parts are slid apart or together.
- **Fix: a stretch along one axis is recorded.** Only the first axis was read, so a stretch along another one said "nothing changed yet". `change` now has `scale_xyz` (one factor for each axis) and `scale_axes` (those axes, before the turn). `scale` is the factor furthest from 1, and is unchanged for a size changed all round.
- **Fix: a part keeps the name it has in the stage.** "left arm" was recorded as "left_arm" and lost its joint and its axes, and with both "arm.1" and "arm1" in a stage a move of the first was recorded on the second.
- **Fix: a reply goes to the comment on the screen.** When two comments were opened quickly and the first answered last, the page showed the first and sent the reply to the second. In the same way, only the stage chosen last is drawn now.
- **Fix: a stage that was rebuilt while the page was open is read with its new joints and axes** the next time it is opened.
- **Fix: a carried part appears once in the after picture**, and a mark with no change shows the part as built in both pictures.

## 0.4.4

- **Fix: a comment, a reply or a submission is no longer lost when two are saved at once.** The bench answers each request on its own thread and rewrote a submission's file in place, so a comment sent while "Publish all" was running could be accepted and then overwritten, and a write that stopped halfway left a broken file. Every change to a submission now holds a lock on the folder (`thread.changing`), which also holds against an assistant replying from another process, and every file is written whole and then swapped in (`thread.write_whole`). On Windows, which has no `fcntl`, the lock holds inside one process only.
- **Fix: two submissions on one part in the same second are both kept.** The second took the first one's id and replaced it. It now gets the next free number at the end of its id.
- **Fix: pressing "Publish all" twice at once notifies once.** Both presses found the same unpublished submissions and each sent a notification.
- **Fix: text with half an emoji in it no longer empties a submission's file.** It has no UTF-8 form, so the write failed after the file was cleared.
- **Fix: a folder whose name starts like a served one is not served.** With `model` served, `/../model-private/file` was answered. Only files inside the served folders are found now, and links placed in the first folder still work.
- **Fix: a part named in another alphabet opens on the threads page.** Its thread and pictures answered 404.
- **Fix: the watcher no longer says "up to date" when it could not read what is behind**, and a repair that raises counts as a failed one, so it is not run again on every pass until a source changes. A source copied back with an older date now counts as a change too.

## 0.4.3

- **A watcher pass no longer reads every source file again when nothing changed.** `import_closure` and `fingerprint` now keep what each file held, keyed by its stat signature (device, inode, size, modification time and change time), and read a file again only when that signature moves. The change time is in the key because every write moves it and no copy can set it back, so a file copied back with its old modification time and the same size is still read again. A reading taken while the file was being written is not kept. Fingerprints are unchanged, so existing stamps still match. On a project of 46 source files whose stale check walks 15 import closures, one pass went from 0.334 to 0.044 CPU seconds, with peak memory unchanged (about 120 MB for the whole process, of which the kept readings are about 1.3 MB).

## 0.4.2

- **`review3d.__version__` can no longer fall behind the release.** It was written by hand beside the version in pyproject.toml, so the two could drift apart. `__version__` now reads the version from the installed package's metadata with `importlib.metadata`, so pyproject.toml is the only place the version is written. A source tree that was never installed reads `0+unknown`. An editable install keeps the version it had when it was installed, so run `pip install -e .` again after changing the version. A new test checks that `__version__` matches pyproject.toml.

## 0.4.1

- **Fix: a sheet that fails is not rebuilt on every pass.** After a repair the watcher reads `stale()` again. Names still behind are recorded as failing and left alone until a source file changes after the failure, and `status()` reports them under `failing` with an `error`. Before, a sheet whose rebuild always failed was rebuilt every `every` seconds for as long as the server ran, holding any job queue it went through. `pass_once` still returns the names it tried, and `last_rebuilt` now lists only those that came fresh.

## 0.4.0

- A watcher's hold file can name its end. When it holds an ISO time with its zone (`2026-10-31T09:00:00+02:00`), `Watcher.held()` holds until then instead of for `hold_s` after the file was touched, for a pause longer than an hour such as a redesign, and never more than `HOLD_MAX_S` (a day) after it was written, so a forgotten hold still ends. An empty file, or anything else, is a plain hold as before. `watch.hold_until(text)` reads the end.

## 0.3.0

- `review3d.bench.watch.stop_on_signals()` ends a bench server on SIGTERM or SIGINT together with every step `run_step` started. The first signal raises SystemExit(0). A signal that comes after it, or while the server is already exiting, only stops the steps, since SystemExit raised in an exit-time callback is printed as a traceback and does nothing.

## 0.2.0

- `fresh.require_current(stamps, name, fp)` refuses a saved input (a pose, a cache) made by code that has changed since, raising `StaleInput`, and warns about one that was never stamped.
- `fresh.import_closure` takes `resolve`, the module a re-export module hands over to, and follows that module in its place.
- `review3d.fresh` tells whether a picture or a stage file shows the current model, by content and not by date. `import_closure` reads the source files a builder reaches by import (lazy and relative imports and parent packages included), `fingerprint` hashes them in an order that depends only on names and contents, `Stamps` records which fingerprint made each picture, `verdict` lets the content check outrank the clock both ways, `Stale` carries the reason, and `lock` keeps one rebuild running at a time and frees itself when its holder died.
- `review3d.bench.watch.Watcher` rebuilds what has fallen behind in the background, waits while the code is being edited or a hold file is fresh, and serves its `status` at `/api/fresh`. `run_step` runs a rebuild step in its own process group and `stop_steps` ends them.
- `say` passes `render_reply`'s options through (`fov`, `mark`, `size`, `stage`, `labels`) and takes `caption`, so a closer reply, or one without a circle that no longer marks anything, is one call and is captioned for what it shows.
- The skill's section on the first print says that nothing stays at one line and that this is not a question for the person: the thin end is changed, measured and shown.
- The skill has a section on what to check before the first print: every wall as the part lies on the plate, the exported file read back as one solid, the slice read back against the saved profile, and how to show a thickening and ask about what is left. Two rows join its failure catalogue.
- Who may post. `Bench(may_post=)` is asked before every POST (submit, comment, publish, rebuild and a project's own routes) and refuses the post with 403 and its reason. `review3d.bench.access.tailnet_users(logins, devices=None)` is one for a bench reached over Tailscale: a program on the same machine may post, a request through Tailscale Serve is judged by the login Serve sets, a direct Tailscale caller by `tailscale whois` of its address, and tagged devices and other addresses are refused. `post_from`, `post_devices` and `tailscale` in the settings file turn it on. What the reviewer posts reaches the assistant as the reviewer's words, so on a bench others can reach this decides who may speak for the reviewer.
- The bench can listen on several addresses. `host` in the settings file (or `--host` given more than once) takes a list, for example `["127.0.0.1", "192.0.2.7"]`, so a bench with no login answers on this machine and on one other address of it, such as a VPN address, and not to other devices on the same local network. An address that is not on the machine yet, such as a VPN address when the bench starts before the VPN, is tried again in the background until it binds.
- `thread.append(..., caption=)` gives a reply picture its own caption. The threads page shows it under the picture, and keeps its usual line (the reviewer's camera, the old position in orange) for a picture without one, so a close-up or a cut-away is no longer described as a view from the reviewer's camera.
- Reply pictures line up with the reviewer's picture. `render_reply` uses the lens (`view.fov`) and the frame (`view.width` by `view.height`, scaled down to at most 1600 px wide) stored with the submission, instead of a fixed lens and size. It also applies each GLB node's transform and the "apart" slider of the parts stage, as the page does, draws the number labels, and draws on the page's background colour.
- The picture shadow. Without an old mesh, `say` and `render_reply` compare the reviewer's before picture with the new render and paint in orange what was model then and is empty space now (`shadow_picture=True` by default). `thread.picture_shadow(before, after)` does the same for any two pictures.
- `say` and `render_reply` take `shift=(x, y, z)`, which moves the stored camera and circle to a stage file whose frame moved since the submission (a build that re-centres the scene, for example).
- `thread.read_png` reads 8-bit PNG files with the standard library and numpy, and `thread.reply_frame(submission)` gives the lens and size a reply uses.
- The bench names a turn's axis (`turn_axis_named`) only when the turn is within 2 degrees of it. The bar was 14 degrees, so a turn with a visible tilt in it was labelled "world z" while `turn_axis` held the tilted axis. Any other turn reads "a free axis", with the nearest named axis and how far from it, for example "a free axis, 11° from world z".
- `write_stages(pivots=, carries=)`. `pivots` gives the point a part turns about on the bench instead of the middle of its box (a hand turns about its wrist), in one stage's coordinates, and each other stage gets it moved with the part. `carries` names the parts that move and turn with it (a cup in a hand), drawn as ghosts with it. The submission still names only the picked part, and `centre_after` is that part's own centre.

## 0.1.1

- stages.json can name the order of the stages, a label for each, and the stage the bench opens on (`write_stages(labels=, order=, default=)`)

## 0.1.0

First release.

- The review bench (`3d-review bench`), with threads, replies drawn from the reviewer's camera and "Publish all"
- `stages.write_stages` and `3d-review stages` to put any meshes on the bench
- The step ledger, which records which pipeline step moved or rebuilt a watched part
- The requirement board, with fault injection that proves each row can go red, and general shape measurements
- The Penpot bridge for 2D outlines in millimetres
- A Claude Code skill, installed with `3d-review skill`
