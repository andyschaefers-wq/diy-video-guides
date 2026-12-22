# Field cheat sheet

The short version of `schemas/schema.json` (guide) and
`schemas/overlay.schema.json` (overlay). Write from this; open the full schemas
only when the renderer complains or you need an edge case. `*` = required.

## guide.json

```
schema_version*: "0.4"
video*: youtube_id*, title*, channel*, duration_s*, captured_at* (YYYY-MM-DD),
        views_at_capture, transcript_source (youtube_auto|youtube_manual|whisper|other),
        creator_chapters (bool)
series: name*, part*, of, detected_from*: [title|description|end_screen|cards|playlist|
        pinned_comment|channel_search|linked_in_description|creator_site|transcript],
        parts*: [{part*, status* (this_video|found|not_found), youtube_id, title, covers,
                  found_via, confidence, part_inferred, duration_s, guide_file}],
        search_url, note                 # only for multi-part videos, see series.md
subject*: kind* (vehicle|toilet|...), params*: { "<kind>.<attr>": param }
hidden_params: [hidden_param]            # 3 to 6, see method.md section 6
project*: title*, summary*, difficulty (easy|moderate|hard|pro_recommended),
          time_estimate_min, tools: [item], parts: [item]
steps*: [ id* (s1..), title*, start_s*, end_s, text*, transcript_quote,
          importance (critical|normal|minor), annotations*: [annotation] ]
research*: search_budget*, searches_used*, comments_scanned, queries: [str],
           fit_searches_used, dropped: [{claim, reason: no_step|over_cap|low_impact|weak_source|off_topic|joke_or_clip,
                     at_s (second it starts, for joke_or_clip)}]
review*: status* (draft|approved|published), notes, reviewer, feedback_url
```

Shared shapes:

```
param:        value* (str|num|bool), label, from (video_said|video_shown|description|inferred|reader)
item:         name*, spec, from ("video", "video_shown", "description" or an annotation id)
source:       tier* (1|2|3), label*, url, quote (under 25 words)
annotation:   id* (a1..), type* (safety|correction|spec|check|clarification|pro_tip|disputed),
              claim*, why_it_matters, confidence* (high|medium|low), overrides_video (bool),
              trigger*: {kind* (comments|missing_spec|safety_check|known_gotcha|product_docs|audio_transcript|possible_joke),
                         at_s (second of the line; needed for possible_joke),
                         comment_threads, comment_likes, creator_replied, note},
              sources*: [source], applies_to: {"<param>": "<value>"}
hidden_param: param*, label*, question*, options: [str], video_value, how_to_check*,
              if_wrong*, cost_of_mistake* (1|2|3), how_common* (1|2|3), blocking (bool),
              ties_to*: {steps: [id], parts: [name]}, found_by*: [str], sources*: [source]
```

## overlay-<label>.json

```
schema_version*: "0.4"
guide_video_id*: same as the guide's video.youtube_id
intake*: kind*, prompt_shown* (x-intake.prompt), required_params*, provided*, missing,
         complete*, reader_confirmed_full_setup, hidden_asked, unresolved_hidden
target*: label, params: { key: param with from "reader" },
         differences: [{param*, video_value*, target_value*,
                        impact* (none|some_steps|major|guide_not_applicable),
                        summary, sources, hard_stop (bool)}]
gate*: outcome* (go|warn|redirect|need_info), score* (0-1), hard_stops, message,
       stage (prescreen|researched), proceed_anyway,
       candidates (redirect only, max 2): [{youtube_id*, title*, est_score*, reason*,
                                            channel, duration_s, views, screened_from}]
step_fit: { "<step id>": {status* (same|modified|skip|extra_step|unknown),
                          changes, because: [param keys], confidence, sources} }
```

Intake templates (required and recommended fields per kind, with the question
wording) are in `overlay.schema.json` under `x-intake.templates`. Read just that
block when you build the intake.
