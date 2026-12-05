"""Static video of a clean slide (PNG) so prep_from_recording.py can use it as the story's screen source.

    python tools/slide_video.py <slide.png> [out.mp4]      # 3840x2160, 30 fps, 120 s, yuv420p; default out = work/slides/<png stem>.mp4
In the story EDL a piece then says  "screen": {"src": "<TAG>", "in": 0}  where TAG is the id registered in the job file
(sources: {"id": "<TAG>", "tag": "<TAG>", "path": "work/slides/<name>.mp4"}).
"""
import subprocess, sys
from pathlib import Path
png = Path(sys.argv[1]); out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('./video-jobs/2026-10-01-strategy-stories/work/slides') / (png.stem + '.mp4')
out.parent.mkdir(parents=True, exist_ok=True)
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-framerate', '30', '-i', str(png), '-t', '120', '-vf', 'scale=3840:2160:flags=lanczos,format=yuv420p',
                '-c:v', 'libx264', '-crf', '12', '-preset', 'veryfast', '-tune', 'stillimage', '-g', '30', '-movflags', '+faststart', str(out)], check=True)
print(out, out.stat().st_size // 1024, 'KB')
