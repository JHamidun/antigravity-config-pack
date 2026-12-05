---
name: "youtube-analytics"
description: "Аналитика YouTube-канала (Data API v3): метрики видео, кластеризация тем, вовлечение. Триггеры: «аналитика ютуб», «почему просмотры упали»"
---


# YouTube Analytics

Deep analytics for YouTube channels via Data API v3. No browser needed.

## Prerequisites

- `YOUTUBE_API_KEY` in `~/.claude/.credentials.master.env`
- `YOUTUBE_CHANNEL_ID` in `~/.claude/.credentials.master.env`
- Python 3.x (stdlib only — json, urllib, datetime, collections)

## Quick Start

```bash
# Load credentials
source ~/.claude/.credentials.master.env

# Fetch all videos metadata
python ~/.gemini/config/skills/youtube-analytics/scripts/yt_fetch.py

# Run analytics report
# NB: yt_analyze.py отсутствует — анализ делает сам агент по JSON из yt_fetch.py
```

## API Endpoints Used

| Endpoint | Purpose | Quota Cost |
|----------|---------|------------|
| `channels?part=statistics,snippet` | Channel overview (subs, total views) | 1 unit |
| `playlistItems?part=snippet` | List all videos from uploads playlist | 1 unit/page |
| `videos?part=statistics,contentDetails,snippet` | Per-video metrics (views, likes, duration) | 1 unit/50 videos |

**Quota:** 10,000 units/day. Full channel scan of 300 videos ≈ 15 units.

## Analytics Modules

### 1. Distribution Analysis
- Views distribution (top 10%, median, bottom 10%)
- Likes-to-views ratio by tier
- Comment density analysis
- Identify viral outliers (>3σ from mean)

### 2. Topic Clustering
- Extract keywords from titles (Russian + English)
- Group by topic: AI models (DeepSeek, GPT, Gemini), companies (NVIDIA, Tesla, Musk), business/money
- Views per topic cluster with engagement rates
- Identify winning vs underperforming topics

### 3. Time & Day Optimization
- Views by day of week (aggregate)
- Views by hour of publication (LOCAL_TZ timezone)
- Best publishing windows
- Seasonal trends (monthly aggregation)

### 4. Duration Analysis
- Group by duration buckets: <30s, 30-60s, 1-3min, 3-10min, 10min+
- Average views per bucket
- Engagement rate (likes/views) per bucket
- Optimal duration range

### 5. Title Analysis
- Title length vs views correlation
- Emoji usage impact
- Question marks / numbers in titles
- Hashtag effectiveness (#topic1 #ai #tech etc.)

### 6. Growth Trajectory
- Cumulative uploads over time
- Publishing frequency (videos/week rolling average)
- Views trend by cohort (first 30 days, 90 days, lifetime)

### 7. Shorts vs Long-Form
- Separate metrics for Shorts (<60s, 9:16) vs regular videos
- Compare engagement rates
- Identify format sweet spot

## Output Format

Generate structured report with:

```
## Channel Overview
- Subscribers: X
- Total videos: X
- Total views: X
- Average views/video: X
- Median views: X

## Top Performers (>3σ)
| # | Title | Views | Likes | Published |
...

## Topic Performance
| Topic | Videos | Avg Views | Best Video |
...

## Publishing Optimization
| Day | Avg Views | Best Hour (LOCAL_TZ) |
...

## Recommendations
1. ...
2. ...
```

## Channel-Specific Context (YourChannel)

Current channel: `@your_handle` (YOUR_YOUTUBE_CHANNEL_ID)

Key findings from last analysis (N videos):
- **Median views:** ~2,300 (skewed by viral hits)
- **Top topics:** DeepSeek, Musk/xAI, NVIDIA, OpenAI
- **Best format:** Shorts 15-25 seconds
- **Best days:** Friday, Wednesday
- **Best time:** 06:00-08:00 LOCAL_TZ
- **Viral pattern:** News-reactive content within 24h of event
- **Title pattern:** 71-100 chars, no emojis, contains trending name
- **Hashtags:** #topic1 #ai #tech (consistent)

## Integration

Works with:
- Skill `shorts-pipeline-creator` — use analytics insights to optimize new content
- Google Docs API — export reports to shareable docs
- Google Sheets — export raw data for visualization

## Common Mistakes

| Mistake | Fix |
|---------|-----|
| API quota exceeded | Cache responses in /tmp/yt_videos.json, don't re-fetch same day |
| Wrong channel ID | UC prefix = channel, UU prefix = uploads playlist. Convert: replace UC→UU |
| Missing duration parsing | ISO 8601 format (PT1M30S). Use regex: `r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?'` |
| Timezone confusion | YouTube API returns UTC. Convert to LOCAL_TZ (+3) for publishing analysis |
