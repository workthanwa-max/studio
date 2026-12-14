# Studio Read API

Studio is a read-only browser over project source data. Every endpoint uses `GET`; no Studio mutation, render, or download endpoint exists. The UI calls these routes through `ui/services/catalog-api.js`.

## Endpoints

| Method and path | Response |
| --- | --- |
| `GET /api/studio/projects` | `{"items": ProjectSummary[], "refresh_warnings": string[]}` |
| `GET /api/studio/projects/{projectId}/overview` | `{project, episodes, counts}` |
| `GET /api/studio/projects/{projectId}/story` | `{canon, episodes}` |
| `GET /api/studio/projects/{projectId}/audio?episode={episodeId}` | `{items: DialogueLine[], episodes}` |
| `GET /api/studio/projects/{projectId}/models` | `{characters, environments, assets}` |
| `GET /api/studio/projects/{projectId}/scenes?episode={episodeId}` | `{items: Scene[], episodes}` |
| `GET /api/studio/projects/{projectId}/timeline?episode={episodeId}` | `EpisodeTimeline` |

`projectId` and optional `episodeId` must match `[A-Za-z0-9_-]{1,100}`. Unknown projects/episodes return `404`; malformed IDs return `400`; unknown Studio sections return `404`. Errors have the shape `{"error":"..."}`.

## Data semantics

- Project IDs map to existing `series_id`; episode IDs are source episode IDs.
- `duration_frames`, `start_frame`, and `end_frame` are integer frame counts. Seconds are derived with each episode's `fps`.
- Audio `timing` comes from `timeline.json`; it is not forced alignment. `audio_available` only means the referenced file exists inside that episode directory.
- Model/environment `asset_available` and asset `file_available` report local file existence. Manifest metadata can exist when the media file does not.
- Timeline tracks include scenes, dialogue/audio events, music/SFX events, and subtitles when those events exist in source data. Empty tracks carry no fabricated waveform or clip.
- Partial data is returned when available; absent media is represented with availability flags and rendered as missing in the UI.

## Example

`GET /api/studio/projects/last-train/timeline?episode=ep-001`

```json
{
  "episode_id": "ep-001",
  "title": "...",
  "episode_number": 1,
  "fps": 24,
  "duration_frames": 240,
  "duration_seconds": 10.0,
  "tracks": [
    {"track_id": "scenes", "label": "ภาพ / ซีน", "kind": "video", "clips": []},
    {"track_id": "dialogue", "label": "บทพูด / เสียง", "kind": "audio", "clips": []},
    {"track_id": "music-sfx", "label": "เพลง / SFX", "kind": "audio", "clips": []},
    {"track_id": "subtitles", "label": "ซับไตเติล", "kind": "subtitle", "clips": []}
  ]
}
```

The example values are illustrative; the endpoint returns values from the selected project files.
