"""New story-v3 project: copy templates/story-v3 into an empty folder OUTSIDE the skill (source only: no media, no accounts, no installs).

    python -B story_project.py <new project dir>

Copies the Remotion project (src/, tools/, public/, package.json, STORYBOARD.md, SERIES.example.md, series.example.json ...) without
node_modules, __pycache__, *.pyc and *.bak (the template keeps two pre-fix backups), then creates public/clips, input, transcript and out.
The folder must be empty or absent and must not be inside the skill or another protected folder (common.writable).
Next: STORYBOARD.md section 0 (npm i, or a junction node_modules -> the shared Remotion runtime), then references/webinar-stories.md.
"""
import argparse
import shutil
from pathlib import Path

from common import SKILL, writable

TEMPLATE = SKILL / 'templates' / 'story-v3'
IGNORE = shutil.ignore_patterns('node_modules', '__pycache__', '*.pyc', '*.bak')
WORK_DIRS = ('public/clips', 'input', 'transcript', 'out')


def create(directory):
    """Copy the template into `directory` and return its resolved path; ValueError when the folder is not allowed or not empty."""
    root = writable(directory)
    if root.exists() and any(root.iterdir()):
        raise ValueError(f'Project folder must be empty or absent: {root}')
    if not TEMPLATE.is_dir():
        raise ValueError(f'No story-v3 template at {TEMPLATE}')
    shutil.copytree(TEMPLATE, root, ignore=IGNORE, dirs_exist_ok=True)
    for name in WORK_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('directory', help='new, empty project folder outside the skill')
    a = p.parse_args()
    try:
        root = create(Path(a.directory).expanduser())
    except ValueError as e:
        raise SystemExit(f'ERROR: {e}')
    print(root)
    print('next: STORYBOARD.md section 0 (npm i or a junction to the shared runtime), then references/webinar-stories.md')


if __name__ == '__main__':
    main()
