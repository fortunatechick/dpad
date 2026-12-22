import json
import re

import pytest

from dpad import catalog as K
from dpad import contract as C

IDS = [p["id"] for p in K.packs()]
APPS = {a.id: a for a in K.apps()}
ALL_REFS = {a.id: C.AppRef(target=f"Test.{a.id}", match=a.match[0] if a.match else None) for a in K.apps()}
LONDON = C.Place(name="London", lat=51.5, lon=-0.1)


def found(*pairs):
    return [C.AppInfo(name=n, target=t) for n, t in pairs]


def gaps(page, grid):
    grid = page.grid or grid
    return grid.cols * grid.rows - sum(t.w * t.h for t in page.tiles)


def test_apps_are_consistent():
    raw = json.loads((C.packs_dir() / "apps.json").read_text("utf-8"))
    assert len(raw) == len(APPS) >= 150
    for a in APPS.values():
        assert a.pack is None or a.pack in IDS, a.id
        assert a.player is None or re.fullmatch(r"[a-z0-9-]{1,40}", a.player), a.id
        assert not any("*" in t[:-1] for t in a.targets), a.id
        for t in a.targets:
            C.AppRef(target=t.rstrip("*"))
    assert {a.player for a in APPS.values()} >= set(
        "spotify apple-music itunes youtube-music tidal deezer amazon-music qobuz soundcloud foobar2000 musicbee aimp winamp vlc "
        "windows-media-player media-player plexamp mediamonkey cider pandora".split())


@pytest.mark.parametrize("id", IDS)
def test_every_pack_is_a_full_grid(id):
    pack = json.loads((C.packs_dir() / f"{id}.json").read_text("utf-8"))
    assert set(pack["apps"]) <= set(APPS) and len(pack["about"]) > 20
    page = K.page(id)
    assert gaps(page, C.Grid()) == 0 and 12 <= len(page.tiles) <= 30 and len(page.name) <= 11
    known = {m.casefold() for a in pack["apps"] for m in APPS[a].match}
    assert {m.casefold() for m in page.autoOpen} <= known
    labels = [t.label for t in page.tiles]
    assert all(labels) and len(set(labels)) == len(labels) and max(map(len, labels)) <= 16


def test_page_ids_never_clash_and_unknown_packs_raise():
    layout = K.setup(C.SetupChoices(packs=["word"]), {})
    again = K.page("word", layout)
    C.Layout.model_validate({**layout.model_dump(), "pages": [*layout.model_dump()["pages"], again.model_dump()]})
    with pytest.raises(KeyError):
        K.page("apps")


def test_shortcuts_focus_the_app_only_when_it_is_clear_which():
    word = K.page("word", refs=ALL_REFS)
    assert all(t.action.args["focus"]["match"] == "WINWORD.EXE" for t in word.tiles)
    chord = next(t for t in K.page("visual-studio", refs=ALL_REFS).tiles if t.label == "Comment")
    assert chord.action.args["steps"][0]["action"]["args"]["focus"]["match"] == "devenv.exe"
    for id in ("browser", "steam", "obs"):       # several apps, or keys meant for the game
        assert not any((t.action.args.get("focus") if t.action else None) for t in K.page(id, refs=ALL_REFS).tiles)


def test_installed_finds_apps_and_nothing_else():
    vlc = "{6D809377-6AF0-444B-8957-A3773F02200E}\\VideoLAN\\VLC\\"
    refs = K.installed(found(
        ("Uninstall Spotify", "X.UninstallSpotify"), ("Spotify", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"),
        ("VideoLAN Website", vlc + "VideoLAN Website.url"), ("Lecteur multimédia VLC", vlc + "vlc.exe"),
        ("Tor Browser", "C:\\Tools\\Tor Browser\\firefox.exe"), ("Adobe Photoshop 2025", "C:\\Adobe\\Photoshop.exe"),
        ("OBS Studio (64bit)", "C:\\obs\\obs64.exe"), ("Outlook", "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows"),
        ("Rechner", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"), ("Steam", "C:\\Steam\\steam.exe"),
        ("Google Meet", "Chrome._crx_abcdefghijkl"), ("WinRAR help", "C:\\WinRAR\\WinRAR.chm"), ("google chrome", "Chrome")))
    assert set(refs) == {"spotify", "vlc", "photoshop", "obs", "outlook", "calculator", "steam", "google-meet", "chrome"}
    assert refs["vlc"].match == "vlc.exe" and refs["steam"].match == "steamwebhelper.exe"
    assert refs["google-meet"].match is None      # a web app runs as chrome.exe, which would find any Chrome window


@pytest.mark.parametrize("screen", list(K.GRIDS))
@pytest.mark.parametrize("keyboard", [True, False])
@pytest.mark.parametrize("napps,npacks", [(0, 0), (1, 1), (7, 3), (13, 8), (25, 17), (60, 20)])
def test_setup_fills_every_page(screen, keyboard, napps, npacks):
    choices = C.SetupChoices(apps=list(APPS)[:napps], packs=IDS[:npacks], screen=screen, keyboard=keyboard,
                             weather=LONDON if napps % 2 else None, player="spotify")
    layout = K.setup(choices, ALL_REFS)
    by_id = {p.id: p for p in layout.pages}
    for p in layout.pages:
        assert gaps(p, layout.grid) == 0, p.id
    reach = {p.id for p in layout.pages if p.nav} | {t.options["page"] for p in layout.pages for t in p.tiles if t.kind == "folder"}
    assert reach == set(by_id)
    assert K._bar_fits([p.name for p in layout.pages if p.nav], screen)
    kinds = {t.kind for p in layout.pages for t in p.tiles}
    assert ("keyboard" in kinds) == keyboard and ("weather" in kinds) == bool(napps % 2)
    opened = {t.action.args["target"] for p in layout.pages for t in p.tiles if t.action and t.action.id == "app.open"}
    assert {f"Test.{a}" for a in choices.apps} <= opened
    assert not any(t.onlyOpen for p in layout.pages for t in p.tiles)


def test_setup_skips_missing_apps_but_not_unknown_ones():
    K.setup(C.SetupChoices(apps=["spotify"]), {})
    with pytest.raises(KeyError):
        K.setup(C.SetupChoices(apps=["no-such-app"]), {})


def test_default_layout_has_nothing_personal():
    layout = K.default_layout()
    assert layout == K.default_layout() and layout.settings.weather is None and layout.pages[0].id == "home"
    targets = {t.action.args["target"] for p in layout.pages for t in p.tiles if t.action and t.action.id == "app.open"}
    assert targets == {"Microsoft.Windows.Explorer", "%USERPROFILE%\\Downloads", "https://duckduckgo.com/", "https://www.youtube.com/", "ms-settings:"}
