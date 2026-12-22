# Multi-part videos

Many DIY projects are split across videos ("part 1 of 3"), and creators often
link the next part only on the end screen or not at all. A reader who follows
part 1 alone ends up with half a cabinet. So check every video for a series,
try to find the other parts, and say plainly on the page which parts you
couldn't find.

This lookup does not count against the research search budget, but keep it
small: about 6 extra video lookups at most (`settings.json` → `series`).

## 1. Is it a series?

Look for any of these:

- A part marker in the title or the first lines of the description:
  "Part 1 of 3", "Pt. 2", "(1/3)", "Episode 4", "part two".
- The transcript saying so: "in the next video", "in part two we'll...",
  "last time we built...". Note the time.
- Description links to other videos of the same channel, or a playlist link.
- A title shaped like `<Series name> | <this part>` where other videos of the
  channel share the same left side.

`fetch.py` does the text checks for you (`series_hints` in `series.json`).
If none of these show up, skip the rest of this file.

## 2. Find the other parts

Try these in order and stop once every part is accounted for.

1. **Links in the description and the pinned comment.**
2. **End screen and cards** (browser route). In the watch page,
   `ytInitialPlayerResponse.endscreen.endscreenRenderer.elements` and
   `ytInitialPlayerResponse.cards` list the linked videos with their titles.
   Creators very often put the next part here and nowhere else.
3. **Playlist.** If the URL had `list=`, or the description links one, read
   `ytInitialData.contents.twoColumnWatchNextResults.playlist`.
4. **Channel search** for the series name:
   `https://www.youtube.com/channel/<channelId>/search?query=<series name>`.
   The ytdlp route does this itself.
5. **Confirm the part number.** Many creators put "part 2 of 3" only in the
   description, so a title match alone doesn't tell you which part it is.
   Read the description of each same-series candidate that has no number in
   its title (fetch the watch page and read `shortDescription`).

With yt-dlp, `fetch.py ytdlp` runs steps 1, 4 and 5 and writes `series.json`.
With browser tools, collect what you saw in steps 2 to 5 as a JSON list of
`{"youtube_id", "title", "description", "via"}` (`via` is `end_screen`,
`cards`, `playlist`, `channel_search`, `linked_in_description` or
`pinned_comment`) and run:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/fetch.py" series "./diy-guides/<id>" candidates.json
```

It matches candidates to part numbers, marks a number as `part_inferred` when
the only same-series video left fills the only gap, and lists the missing parts.
Check its result against what you saw; you decide what goes in the guide.

## 3. Put it in the guide

Fill `series` in `guide.json` (see `fields.md`):

- One entry per part, this video included (`status: this_video`). Give each
  found part a one-line `covers` from its title or description.
- A part you couldn't find stays in the list with `status: not_found`. Never
  drop it. Add `search_url` (the channel search link) so the reader can look.
- `note` for anything surprising, such as the video promising a part that
  doesn't exist ("No part covers doors"), or parts that link to each other
  only on the end screen.
- The project `summary` says which part this is and what the other parts cover.
  Don't call part 1 the whole project.
- If you already made a guide for another part, set its `guide_file` to the
  relative path so the pages link to each other.

The renderer shows a series box under the summary and a "Not done yet" box
after the last step pointing to the next part. If `of` is set and a part is
missing from `parts`, it adds it as not found and warns.

## 4. Tell the user

In the hand-over, say which parts you found and how ("part 2 was only on the
end screen"), name any part you couldn't find, and offer to make guides for
the other parts. Each part gets its own guide folder; don't merge videos into
one guide, because every step's ▶ button points at one video.
