"""Story folders, the story player, story requests and the button light."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from core.states import State
from services import story_library as lib
from services.story_player import StoryPlayer, _sentence_at


@pytest.fixture(autouse=True)
def _pygame():
    pygame.init()
    yield


def make_story(root, lang="en", name="01_test", scenes=(("0:00", "One. Two."), ("0:20", "Three.")),
               sticker=False, skip=(), audio="story.mp3", keywords=None):
    folder = root / lang / name
    (folder / "images").mkdir(parents=True)
    (folder / "text").mkdir()
    if "title" not in skip:
        (folder / "title.txt").write_text("ಆನೆ ಮತ್ತು ಇಲಿ\nThe Elephant and the Mouse\n", encoding="utf-8")
    if "audio" not in skip:
        (folder / audio).write_bytes(b"ID3fake")
    if keywords is not None:
        (folder / "keywords.txt").write_text(keywords, encoding="utf-8")
    lines = []
    for i, (t, words) in enumerate(scenes, 1):
        stem = f"scene_{i:02d}"
        lines.append(f"{stem} {t}")
        if f"image{i}" not in skip:
            pygame.image.save(pygame.Surface((40, 30)), str(folder / "images" / f"{stem}.png"))
        (folder / "text" / f"{stem}.txt").write_text(words, encoding="utf-8")
    if "timings" not in skip:
        (folder / "timings.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if sticker:
        pygame.image.save(pygame.Surface((40, 30)), str(folder / "images" / "sticker.png"))
    return folder


# ── Library ──────────────────────────────────────────────────────────────────

def test_parse_time():
    assert lib.parse_time("0:00") == 0
    assert lib.parse_time("0:18.5") == 18.5
    assert lib.parse_time("1:02") == 62
    assert lib.parse_time("41") == 41
    for bad in ("", "a:b", "1::2", "-3"):
        with pytest.raises(ValueError):
            lib.parse_time(bad)


def test_sentences_split_in_all_three_languages():
    assert lib.split_sentences("One. Two! Three?") == ["One.", "Two!", "Three?"]
    assert lib.split_sentences("ಆನೆ ಬಂತು. ಇಲಿ ಓಡಿತು.") == ["ಆನೆ ಬಂತು.", "ಇಲಿ ಓಡಿತು."]
    assert lib.split_sentences("हाथी आया। चूहा भागा।") == ["हाथी आया।", "चूहा भागा।"]


def test_load_story(tmp_path):
    story = lib.load_story(make_story(tmp_path, "kn", sticker=True))
    assert story.language == "kn" and story.name == "kn/01_test"
    assert (story.title, story.title_en) == ("ಆನೆ ಮತ್ತು ಇಲಿ", "The Elephant and the Mouse")
    assert [s.start for s in story.scenes] == [0, 20]
    assert story.scenes[0].sentences == ["One.", "Two."]
    assert story.scenes[1].image.name == "scene_02.png"
    assert story.sticker.name == "sticker.png"


@pytest.mark.parametrize("skip,message", [
    (("audio",), "story.mp3 is missing"),
    (("timings",), "timings.txt is missing"),
    (("image2",), "images/scene_02.png is missing"),
    (("title",), "title.txt is missing"),
])
def test_missing_files_are_named(tmp_path, skip, message):
    with pytest.raises(lib.StoryError, match=message.replace(".", r"\.")):
        lib.load_story(make_story(tmp_path, skip=skip))


def test_bad_timings_are_explained(tmp_path):
    folder = make_story(tmp_path)
    (folder / "timings.txt").write_text("scene_01 0:00\nscene_02 zero\n")
    with pytest.raises(lib.StoryError, match="not a time"):
        lib.load_story(folder)
    (folder / "timings.txt").write_text("scene_01 0:00\nscene_02 0:20\nscene_03 0:10\n")
    with pytest.raises(lib.StoryError, match="must go up"):
        lib.load_story(folder)


def test_picker_takes_turns_and_falls_back_to_english(tmp_path):
    make_story(tmp_path, "kn", "01_a")
    make_story(tmp_path, "kn", "02_b")
    make_story(tmp_path, "en", "01_c")
    make_story(tmp_path, "kn", "03_broken", skip=("audio",))
    picker = lib.StoryPicker(tmp_path)
    assert [picker.pick("kn").folder.name for _ in range(3)] == ["01_a", "02_b", "01_a"]
    assert picker.pick("hi").name == "en/01_c"   # no Hindi story yet
    assert lib.StoryPicker(tmp_path / "empty").pick("en") is None


def test_rhymes_load_like_stories_with_keywords(tmp_path):
    make_story(tmp_path, "kn", "01_aane_bantu_aane", audio="rhyme.mp3",
               keywords="ಆನೆ ಬಂತೊಂದಾನೆ\nAane Bantondaane!\n\n# a note\naane banthu\n")
    rhyme = lib.load_story(tmp_path / "kn" / "01_aane_bantu_aane", kind=lib.RHYME)
    assert rhyme.kind == "rhyme" and rhyme.audio.name == "rhyme.mp3"
    assert rhyme.keywords == ["ಆನೆ ಬಂತೊಂದಾನೆ", "aane bantondaane", "aane banthu"]
    assert rhyme.asked_for_in("Sing Aane Bantondaane please")
    assert rhyme.asked_for_in("ಆನೆ ಬಂತೊಂದಾನೆ ಹಾಡು")
    assert not rhyme.asked_for_in("sing a rhyme")
    # keywords.txt is optional
    make_story(tmp_path, "en", "01_twinkle", audio="rhyme.mp3")
    assert lib.load_story(tmp_path / "en" / "01_twinkle", kind=lib.RHYME).keywords == []
    # a rhyme with no recording names rhyme.mp3
    make_story(tmp_path, "hi", "01_x", skip=("audio",))
    with pytest.raises(lib.StoryError, match="rhyme.mp3 is missing"):
        lib.load_story(tmp_path / "hi" / "01_x", kind=lib.RHYME)


def test_rhyme_picker_uses_the_rhymes_folder_and_names(tmp_path, monkeypatch):
    rhymes = tmp_path / "rhymes"
    make_story(rhymes, "kn", "01_aane", audio="rhyme.mp3", keywords="aane bantondaane\n")
    make_story(rhymes, "en", "01_twinkle", audio="rhyme.mp3", keywords="twinkle twinkle\nlittle star\n")
    make_story(rhymes, "en", "02_baa", audio="rhyme.mp3", keywords="baa baa\n")
    monkeypatch.setenv("RHYMES_DIR", str(rhymes))
    picker = lib.StoryPicker(kind=lib.RHYME)
    # named: played even when the language differs
    assert picker.pick("kn", "sing twinkle twinkle little star").name == "en/01_twinkle"
    assert picker.pick("en", "aane bantondaane please").name == "kn/01_aane"
    # not named: the asked-for language, taking turns
    assert picker.pick("kn", "sing a rhyme").name == "kn/01_aane"
    assert [picker.pick("en").name for _ in range(3)] == ["en/01_twinkle", "en/02_baa", "en/01_twinkle"]
    # no Hindi rhyme: English
    assert picker.pick("hi", "कविता सुनाओ").language == "en"


def test_checker_reports_problems(tmp_path, capsys):
    make_story(tmp_path, "en", "01_ok")
    assert lib._check(tmp_path) == 0
    make_story(tmp_path, "hi", "01_bad", skip=("timings",))
    assert lib._check(tmp_path) == 1
    out = capsys.readouterr().out
    assert "OK   en/01_ok" in out and "FIX  hi/01_bad: timings.txt is missing" in out


# ── Player ───────────────────────────────────────────────────────────────────

class FakeAudio:
    def __init__(self, length=40.0):
        self.pos, self.len, self.played, self.stopped = 0.0, length, None, False

    def play(self, path):
        self.played = path

    def stop(self):
        self.stopped = True

    def position(self):
        return None if self.pos is None or self.pos >= self.len else self.pos

    def length(self, path):
        return self.len


class FakePrinter:
    def __init__(self):
        self.busy, self.jobs = False, []

    def is_busy(self):
        return self.busy

    def start_print(self, surface):
        self.jobs.append(surface)
        self.busy = True


def _player(tmp_path, print_seconds=20, length=40.0, **kw):
    story = lib.load_story(make_story(tmp_path, **kw))
    audio, printer = FakeAudio(length), FakePrinter()
    loaded = []
    player = StoryPlayer(printer, audio, load_image=lambda p: loaded.append(p.name) or p.name,
                         print_seconds=print_seconds)
    player.start(story)
    return player, audio, printer, story


def test_scene_picture_and_words_follow_the_audio_without_printing(tmp_path):
    player, audio, printer, story = _player(tmp_path)
    assert audio.played == story.audio
    assert player.image == "scene_01.png" and player.sentence == "One."

    audio.pos = 15.0                      # second half of scene 1
    player.update()
    assert player.sentence == "Two." and player.scene_index == 0

    audio.pos = 19.0                      # just before the print is due (40 - 20)
    player.update()
    assert printer.jobs == []             # scenes are not printed

    audio.pos = 21.0                      # scene 2 starts
    player.update()
    assert player.image == "scene_02.png" and player.sentence == "Three."


def test_one_sticker_printed_so_it_finishes_with_the_story(tmp_path):
    player, audio, printer, _ = _player(tmp_path, sticker=True)
    audio.pos = 19.9
    player.update()
    assert printer.jobs == []
    audio.pos = 20.0                      # 40 s story - 20 s print
    player.update()
    assert printer.jobs == ["sticker.png"]
    audio.pos = None                      # narration over, print still going
    player.update()
    assert player.narration_done and not player.is_finished()
    printer.busy = False
    player.update()
    assert player.is_finished() and printer.jobs == ["sticker.png"] and player.printed == 1


def test_last_scene_printed_when_there_is_no_sticker(tmp_path):
    player, audio, printer, _ = _player(
        tmp_path, scenes=(("0:00", "A."), ("0:05", "B."), ("0:10", "C.")))
    audio.pos = 25.0
    player.update()
    printer.busy = False
    audio.pos = None
    player.update()
    assert printer.jobs == ["scene_03.png"]
    assert player.is_finished()


def test_short_story_prints_at_once(tmp_path):
    player, audio, printer, _ = _player(tmp_path, sticker=True, length=10.0)
    assert printer.jobs == ["sticker.png"]


def test_unknown_length_prints_when_narration_ends(tmp_path):
    story = lib.load_story(make_story(tmp_path, sticker=True))
    audio, printer = FakeAudio(), FakePrinter()
    audio.length = lambda path: None
    player = StoryPlayer(printer, audio, load_image=lambda p: p.name, print_seconds=20)
    player.start(story)
    audio.pos = 39.0
    player.update()
    assert printer.jobs == []
    audio.pos = None
    player.update()
    assert printer.jobs == ["sticker.png"]


def test_print_seconds_setting(monkeypatch):
    monkeypatch.setenv("STORY_PRINT_SECONDS", "15")
    assert StoryPlayer(audio=FakeAudio()).print_seconds == 15
    monkeypatch.setenv("STORY_PRINT_SECONDS", "oops")
    assert StoryPlayer(audio=FakeAudio()).print_seconds == 20


def test_press_stops_story_only_after_the_grace_moment(tmp_path):
    story = lib.load_story(make_story(tmp_path, sticker=True))
    now = [100.0]
    audio, printer = FakeAudio(), FakePrinter()
    player = StoryPlayer(printer, audio, load_image=lambda p: p.name, print_seconds=20,
                         clock=lambda: now[0])
    assert not player.can_be_stopped()          # nothing playing yet
    player.start(story)
    now[0] = 100.5                              # bounce of the release that asked for it
    assert not player.can_be_stopped()
    now[0] = 101.0
    assert player.can_be_stopped()


def test_stopping_mid_story_stops_sound_and_drops_the_print(tmp_path):
    story = lib.load_story(make_story(tmp_path, sticker=True))
    audio, printer = FakeAudio(), FakePrinter()
    printer.busy = True                         # printer busy, so the sticker waits in the queue
    player = StoryPlayer(printer, audio, load_image=lambda p: p.name, print_seconds=20)
    player.start(story)
    audio.pos = 25.0                            # sticker is due and queued
    player.update()
    assert player.prints_waiting() == 2
    player.stop()
    assert audio.stopped and player.story is None
    printer.busy = False
    player.update()
    assert printer.jobs == [] and not player.can_be_stopped()


def test_sentence_share_follows_length():
    sentences = ["Short.", "A much much longer sentence here."]
    assert _sentence_at(sentences, 0, 40, 3) == "Short."
    assert _sentence_at(sentences, 0, 40, 10) == sentences[1]
    assert _sentence_at(sentences, 0, None, 30) == "Short."   # unknown length
    assert _sentence_at([], 0, 10, 5) == ""


@pytest.mark.parametrize("mode", ["L", "1", "P", "RGB"])
def test_line_art_in_any_png_mode_can_be_shown_and_printed(tmp_path, mode):
    from PIL import Image
    from services.story_player import load_picture
    from ui.story_screen import StoryScreen
    path = tmp_path / "scene.png"
    Image.new(mode, (300, 200), 0).save(path)
    img = load_picture(path)
    assert img.get_bitsize() >= 24 and img.get_size() == (300, 200)
    player = type("P", (), {"story": type("S", (), {"title": "t"})(), "image": img, "sentence": "Hi.",
                            "narration_done": False})()
    StoryScreen(player).render(pygame.Surface((720, 720)))


def test_story_screen_draws(tmp_path):
    from ui.story_screen import StoryScreen
    story = lib.load_story(make_story(tmp_path, "kn", scenes=(("0:00", "ಆನೆ ಬಂತು. ಇಲಿ ಓಡಿತು."),)))
    player = StoryPlayer(FakePrinter(), FakeAudio())
    player.start(story)
    surface = pygame.Surface((720, 720))
    StoryScreen(player).render(surface)
    player.narration_done = True
    StoryScreen(player).render(surface)
    StoryScreen(None).render(surface)


# ── Story request from the backend ───────────────────────────────────────────

def test_backend_story_answer_skips_the_picture(monkeypatch):
    from services.ai_service import AIService
    from services.backend_client import StickerResult
    monkeypatch.delenv("AI_BACKEND_MODE", raising=False)

    class StoryClient:
        def submit_sticker_stream(self, wav):
            yield "job", {"job_id": "j"}
            yield "text", {"text": "ಕಥೆ ಹೇಳು", "language": "kn"}
            yield "done", {"intent": "story", "language": "kn"}

        def download(self, url):
            raise AssertionError("a story needs no picture")

    ai = AIService(client=StoryClient())
    ai.start_generation("rec.wav")
    ai._thread.join(3)
    assert ai.is_done() and not ai.has_failed()
    assert ai.get_story_language() == "kn" and ai.get_image() is None
    ai.reset()
    assert ai.get_story_language() is None

    assert StickerResult.from_json("j", {"intent": "story"}).intent == "story"
    assert StickerResult.from_json("j", {}).intent == "sticker"


@pytest.mark.parametrize("done,kind,language", [
    # English speech asking for a Kannada story: play_language wins
    ({"intent": "story", "language": "en", "play_language": "kn"}, "story", "kn"),
    ({"intent": "rhyme", "language": "hi", "play_language": "hi"}, "rhyme", "hi"),
    # an older backend sends only the spoken language
    ({"intent": "story", "language": "kn-IN"}, "story", "kn"),
])
def test_backend_story_or_rhyme_language(monkeypatch, done, kind, language):
    from services.ai_service import AIService
    monkeypatch.delenv("AI_BACKEND_MODE", raising=False)

    class Client:
        def submit_sticker_stream(self, wav):
            yield "job", {"job_id": "j"}
            yield "text", {"text": "tell me a story in Kannada", "language": done["language"]}
            yield "done", done

    ai = AIService(client=Client())
    ai.start_generation("rec.wav")
    ai._thread.join(3)
    assert ai.is_done() and ai.get_story_kind() == kind and ai.get_story_language() == language
    assert ai.get_text() == "tell me a story in Kannada"


def test_no_story_message():
    from ui.error_screen import ErrorScreen

    class AI:
        def get_error_code(self):
            return "NO_STORY"

    assert ErrorScreen({}, AI()).lines == ("No stories yet.", "Ask me for a picture!")


def test_no_rhyme_message():
    from ui.error_screen import ErrorScreen

    class AI:
        def get_error_code(self):
            return "NO_RHYME"

    assert ErrorScreen({}, AI()).lines == ("No rhymes yet.", "Ask me for a picture!")


# ── Button light ─────────────────────────────────────────────────────────────

def test_button_light_follows_the_state():
    from services.button_light import ButtonLight

    class LED:
        def __init__(self):
            self.calls = []

        def on(self):
            self.calls.append("on")

        def off(self):
            self.calls.append("off")

        def pulse(self, **kw):
            self.calls.append("pulse")

    led = LED()
    light = ButtonLight(led)
    for state in (State.IDLE, State.IDLE, State.LISTENING, State.PROCESSING,
                  State.STORY, State.DISPLAYING, State.ERROR):
        light.show(state)
    assert led.calls == ["on", "pulse", "off", "on"]   # repeats are not resent


def test_button_light_without_hardware(monkeypatch):
    from services.button_light import ButtonLight
    monkeypatch.setenv("BUTTON_LED_PIN", "")
    light = ButtonLight()
    light.show(State.IDLE)  # no LED: nothing happens, nothing breaks
    assert light.pattern == "on"


def test_no_oops_message_for_unexpected_problems():
    """Unexpected problems have no message: main.py goes straight back to
    Press to Start. Only guidance codes show words."""
    from ui.error_screen import ErrorScreen

    class AI:
        def __init__(self, code):
            self.code = code

        def get_error_code(self):
            return self.code

    assert ErrorScreen.message_for(AI("STT_FAILED")) is None
    assert ErrorScreen.message_for(AI(None)) is None
    assert ErrorScreen.message_for(None) is None
    assert ErrorScreen.message_for(AI("LANGUAGE_NOT_SUPPORTED"))
    screen = ErrorScreen({}, AI("STT_FAILED"))
    surface = pygame.Surface((720, 720))
    screen.render(surface)
    red = sum(1 for x in range(0, 720, 4) for y in range(0, 720, 4)
              if surface.get_at((x, y))[0] > 150 and surface.get_at((x, y))[1] < 60)
    assert red == 0                                   # the red "Oops" line is gone


def test_main_routes_every_problem_through_one_place():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    assert src.count("sm.transition(State.ERROR") == 1          # only inside something_went_wrong
    assert src.count("something_went_wrong(") >= 5              # definition + 4 callers
