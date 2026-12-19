"""Pre-recorded stories and rhymes kept on the Pi.

Folder layout (the same in Google Drive and on the Pi; rhymes/ is laid out
the same way, with rhyme.mp3 instead of story.mp3):

    stories/
      en/  kn/  hi/                    one folder per language
        01_ane_mattu_ili/              number + short name
          title.txt                    line 1: title; line 2: English title
          keywords.txt                 optional: words that ask for this one
                                       ("twinkle twinkle"), one per line
          story.mp3                    the whole story, one recording
          timings.txt                  "scene_01 0:00" - when each scene starts
          images/scene_01.png          shown when scene 1 starts
          images/sticker.png           optional, the one picture printed at the end
                                       (without it, the last scene's picture)
          text/scene_01.txt            words narrated in scene 1, shown on screen

The app works everything out from the file names. Check the folders with:

    python -m services.story_library            # checks STORIES_DIR and RHYMES_DIR
    python -m services.story_library some/dir   # checks another folder
"""

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ("en", "kn", "hi")
STORY, RHYME = "story", "rhyme"
KINDS = (STORY, RHYME)
AUDIO_NAMES = {
    STORY: ("story.mp3", "story.ogg", "story.wav"),
    RHYME: ("rhyme.mp3", "rhyme.ogg", "rhyme.wav"),
}
IMAGE_EXTS = (".png", ".jpg", ".jpeg")

_SCENE_RE = re.compile(r"^scene_(\d+)$")
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+|\n+")
_NOT_WORD = re.compile(r"[^\w\u0900-\u097f\u0c80-\u0cff]+")


class StoryError(ValueError):
    """A story folder that does not follow the layout."""


def stories_dir() -> Path:
    raw = os.getenv("STORIES_DIR")
    return Path(raw).expanduser() if raw else PROJECT_ROOT / "stories"


def rhymes_dir() -> Path:
    raw = os.getenv("RHYMES_DIR")
    return Path(raw).expanduser() if raw else PROJECT_ROOT / "rhymes"


def library_dir(kind: str = STORY) -> Path:
    return rhymes_dir() if kind == RHYME else stories_dir()


def simplify(text: str) -> str:
    """Lower case, punctuation gone, single spaces: for matching keywords."""
    return " ".join(_NOT_WORD.sub(" ", (text or "").casefold()).split())


def parse_time(value: str) -> float:
    """'0:18.5' -> 18.5, '1:02' -> 62.0, '41' -> 41.0."""
    value = value.strip()
    parts = value.split(":")
    if len(parts) > 3 or not all(p.strip() for p in parts):
        raise ValueError(value)
    seconds = 0.0
    for p in parts:
        seconds = seconds * 60 + float(p)
    if seconds < 0:
        raise ValueError(value)
    return seconds


def split_sentences(text: str) -> list[str]:
    """Split a scene's words into sentences for the screen."""
    return [s.strip() for s in _SENTENCE_END.split(text or "") if s and s.strip()]


@dataclass
class Scene:
    number: int
    start: float              # seconds from the start of story audio
    image: Path
    text: str = ""
    sentences: list[str] = field(default_factory=list)


@dataclass
class Story:
    folder: Path
    language: str
    title: str
    title_en: str
    audio: Path
    scenes: list[Scene]
    sticker: Optional[Path] = None
    kind: str = STORY
    keywords: list[str] = field(default_factory=list)

    def asked_for_in(self, heard: str) -> bool:
        """True if what the child said names this one ("twinkle twinkle")."""
        heard = f" {simplify(heard)} "
        return any(f" {k} " in heard for k in self.keywords)

    @property
    def name(self) -> str:
        return f"{self.language}/{self.folder.name}"


def _find_image(images: Path, stem: str) -> Optional[Path]:
    for ext in IMAGE_EXTS:
        p = images / f"{stem}{ext}"
        if p.is_file():
            return p
    return None


def load_story(folder: Path, language: Optional[str] = None, kind: str = STORY) -> Story:
    """Read one story or rhyme folder. Raises StoryError saying what is wrong."""
    folder = Path(folder)
    language = language or folder.parent.name
    problems = []

    title_file = folder / "title.txt"
    lines = []
    if title_file.is_file():
        lines = [l.strip() for l in title_file.read_text(encoding="utf-8").splitlines() if l.strip()]
    else:
        problems.append("title.txt is missing")
    title = lines[0] if lines else folder.name
    title_en = lines[1] if len(lines) > 1 else title

    keywords = []
    keywords_file = folder / "keywords.txt"
    if keywords_file.is_file():
        for line in keywords_file.read_text(encoding="utf-8-sig").splitlines():
            k = simplify(line)
            if k and not line.strip().startswith("#") and k not in keywords:
                keywords.append(k)

    names = AUDIO_NAMES[kind] + tuple(n for k in KINDS if k != kind for n in AUDIO_NAMES[k])
    audio = next((folder / n for n in names if (folder / n).is_file()), None)
    if audio is None:
        problems.append(f"{AUDIO_NAMES[kind][0]} is missing")

    timings_file = folder / "timings.txt"
    timings = []
    if not timings_file.is_file():
        problems.append("timings.txt is missing")
    else:
        for n, raw in enumerate(timings_file.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            bits = line.split()
            m = _SCENE_RE.match(bits[0]) if len(bits) == 2 else None
            if not m:
                problems.append(f"timings.txt line {n}: expected 'scene_01 0:00', got '{line}'")
                continue
            try:
                timings.append((int(m.group(1)), bits[0], parse_time(bits[1])))
            except ValueError:
                problems.append(f"timings.txt line {n}: '{bits[1]}' is not a time like 0:18.5")
        if not timings and not problems:
            problems.append("timings.txt has no scenes")
        starts = [t for _, _, t in timings]
        if starts != sorted(starts):
            problems.append("timings.txt: scene times must go up")
        if timings and starts[0] > 0.5:
            problems.append("timings.txt: the first scene should start at 0:00")

    images, texts = folder / "images", folder / "text"
    scenes = []
    for number, stem, start in timings:
        image = _find_image(images, stem)
        if image is None:
            problems.append(f"images/{stem}.png is missing")
        text_file = texts / f"{stem}.txt"
        text = text_file.read_text(encoding="utf-8").strip() if text_file.is_file() else ""
        if not text:
            problems.append(f"text/{stem}.txt is missing or empty")
        scenes.append(Scene(number, start, image, text, split_sentences(text)))

    if problems:
        raise StoryError(f"{language}/{folder.name}: " + "; ".join(problems))
    return Story(folder, language, title, title_en, audio, scenes, _find_image(images, "sticker"),
                 kind, keywords)


def list_stories(root: Optional[Path] = None, language: Optional[str] = None, report=None,
                 kind: str = STORY) -> list[Story]:
    """Every valid story (or rhyme), sorted by language then folder name.

    Broken folders are skipped; `report(message)` hears why.
    """
    root = Path(root) if root else library_dir(kind)
    found = []
    for lang in LANGUAGES:
        if language and lang != language:
            continue
        lang_dir = root / lang
        if not lang_dir.is_dir():
            continue
        for folder in sorted(p for p in lang_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
            try:
                found.append(load_story(folder, lang, kind))
            except StoryError as e:
                if report:
                    report(str(e))
    return found


class StoryPicker:
    """Picks a story (or rhyme) to play.

    1. One the child named, from its keywords.txt ("twinkle twinkle"),
       in any language (the asked-for language first).
    2. Otherwise takes turns through those of the asked-for language,
       so a demo shows each one; if there are none, English, then any.
    """

    def __init__(self, root: Optional[Path] = None, kind: str = STORY):
        self.root = root
        self.kind = kind
        self._next = {}

    def pick(self, language: Optional[str], heard: str = "") -> Optional[Story]:
        tag = f"[{self.kind.upper()}]"
        report = lambda msg: print(f"{tag} skipped: {msg}", flush=True)
        if heard:
            named = [s for s in list_stories(self.root, report=report, kind=self.kind)
                     if s.asked_for_in(heard)]
            if named:
                named.sort(key=lambda s: s.language != language)
                print(f"{tag} asked for by name: {named[0].name}", flush=True)
                return named[0]
        for lang in [language, "en", None]:
            if lang is not None and lang not in LANGUAGES:
                continue
            stories = list_stories(self.root, lang, report=report, kind=self.kind)
            if stories:
                key = lang or "*"
                i = self._next.get(key, 0) % len(stories)
                self._next[key] = i + 1
                if lang != language:
                    print(f"{tag} no {language} {self.kind}; playing {stories[i].name}", flush=True)
                return stories[i]
        return None


def _check(root: Path, kind: str = STORY) -> int:
    print(f"Checking {kind}s in {root}")
    problems = []
    stories = list_stories(root, report=problems.append, kind=kind)
    for s in stories:
        extra = " + end sticker" if s.sticker else ""
        words = f", asked for by: {', '.join(s.keywords)}" if s.keywords else ""
        print(f"  OK   {s.name}: '{s.title_en}', {len(s.scenes)} scenes{extra}{words}")
    for p in problems:
        print(f"  FIX  {p}")
    if not stories and not problems:
        print(f"  No {kind}s found (expected folders like en/01_name/)")
    return 1 if problems else 0


def _guess_kind(root: Path) -> str:
    if "rhyme" in root.name.lower() or any(root.glob("*/*/rhyme.*")):
        return RHYME
    return STORY


if __name__ == "__main__":
    if len(sys.argv) > 1:
        root = Path(sys.argv[1])
        sys.exit(_check(root, _guess_kind(root)))
    sys.exit(max(_check(stories_dir(), STORY), _check(rhymes_dir(), RHYME)))
