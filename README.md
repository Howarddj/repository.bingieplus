# Bingie Plus Repository

A Kodi repository for Howarddj's Bingie skin work and the Prism / Simkl add-ons that go with it.

## Install

**Option 1: zip file**

1. Download [`repository.bingieplus-1.0.0.zip`](https://github.com/Howarddj/repository.bingieplus/raw/main/repository.bingieplus-1.0.0.zip) to your Kodi device.
2. Kodi: **Settings > Add-ons > Install from zip file**, pick the zip. (Allow "Unknown sources" first if Kodi asks.)
3. **Install from repository > Bingie Plus Repository**, then install what you want.

**Option 2: file manager source** (needs GitHub Pages switched on for this repo, from the `main` branch root)

Add `https://howarddj.github.io/repository.bingieplus/` as a source in Kodi's File manager, then use **Install from zip file** on it.

## What's in it

| Add-on | Version | What it is |
|---|---|---|
| `skin.bingie` | 3.0.10 | Bingie ported to Skin Shortcuts v3, with the hub icon set, notification restyle, the extra fonts Prism and Seren dialogs need on 4K, and the "Use Simkl" option. Built from the `Piers` branch of [Howarddj/skin.bingie](https://github.com/Howarddj/skin.bingie). |
| `plugin.video.tmdb.bingie.helper` | 1.0.5 | TMDb Bingie Helper with Simkl as an alternative to Trakt (login, scrobbling, watched status, resume points, sync menu), QR codes on the Simkl and Trakt logins, and a faster hand-off to Prism / Seren when you pick a title. |
| `plugin.video.prism.simkllists` | 1.4.0 | Companion for Prism: browse your Simkl custom lists, use them as widgets, and one "Simkl lists..." right-click entry to add or remove titles and create lists. Widget items carry Prism's clearlogos, ratings and watched indicators (read-only from Prism's data, with TMDB logos as a fallback). Prism itself isn't changed. Needs Simkl PRO/VIP. |
| `service.prism.screensaver` | 1.1.1 | Prism Screensaver Fix: Kodi draws dialogs above the screensaver, so it stays hidden behind Prism's source list. This service hides the list while your screensaver runs and brings it back, still open, when you wake it (or blanks the screen instead). Prism itself isn't changed ([source](https://github.com/Howarddj/service.prism.screensaver)). |
| `plugin.program.videothemes` | 1.0.0 | Seren & Prism Theme Installer: installs Seren / Prism themes from Kodi repositories, keeps them updated, and switches the theme to match the Kodi skin you're using. |
| `prism.theme.bingie` | 1.5.0 | Bingie theme for Prism, as a repository add-on ([source](https://github.com/Howarddj/prism.theme.bingie)). |
| `seren.theme.bingie` | 1.5.0 | Bingie theme for Seren, as a repository add-on ([source](https://github.com/Howarddj/seren.theme.bingie)). |

### Themes for Prism and Seren

The Bingie themes are packaged as Kodi add-ons, so they install and update from this repository like everything else:

- **Install from repository > Bingie Plus Repository > Services > Bingie theme for Prism** (or Seren). Kodi pulls in the Theme Installer with it, and the theme appears in Prism's / Seren's Theme Manager straight away.
- Or open **Seren & Prism Theme Installer** (Program add-ons) to browse themes from all your repositories, switch themes, or pair a theme with a Kodi skin.
- With the Bingie skin active, Prism and Seren switch to the Bingie theme by themselves; change Kodi skin and they go back to their default theme (both can be turned off in the installer's settings).

The plain Theme Manager zips are still here for installing by hand (**Tools > Theme Manager > Install Theme > Browse**):
[`themes/prism.theme.bingie-1.5.0.zip`](themes/prism.theme.bingie-1.5.0.zip), [`themes/seren.theme.bingie-1.5.0.zip`](themes/seren.theme.bingie-1.5.0.zip). Installed that way they update from their own GitHub repos instead of from this repository.

## Dependencies from other repositories

`skin.bingie` also needs add-ons this repository doesn't carry:

- `script.bingie.helper`, `script.bingie.toolbox`, `script.bingie.widgets` (from the original Bingie author's repository)
- `script.skinshortcuts` 3.0.1 or later
- `resource.images.studios.coloured`, `resource.images.studios.white`, `plugin.program.autocompletion` (official Kodi repository)

Prism Simkl Lists and Prism Screensaver Fix need Prism (`plugin.video.prism`) from its own repository.

## Layout

- `repository.bingieplus/`: the repository add-on
- `src/`: source for the add-ons that live only here (helper 1.0.5, Simkl Lists, Screensaver Fix, Theme Installer)
- `zips/`: what Kodi reads (`addons.xml`, `addons.xml.md5`, one folder of zips per add-on)
- `themes/`: Prism and Seren Theme Manager zips
- `build_repo.py`: rebuilds `zips/`
- `make_theme_addon.py`: wraps a Prism / Seren theme as a theme add-on in `zips/`

## Updating

1. Change the add-on and bump the `version` in its `addon.xml`.
2. Run `python3 build_repo.py /path/to/skin.bingie` (leave the path off if the skin hasn't changed).
3. Commit and push. Kodi picks up the new version on its next repository check.

### Updating a theme

Bump `version` in the theme repo's `resources/skins/meta.json`, then build its add-on and the index:

```
python3 make_theme_addon.py /path/to/prism.theme.bingie --target plugin.video.prism --id prism.theme.bingie \
  --name "Bingie theme for Prism" --kodi-skin skin.bingie --provider Howarddj --min-target-version 1.0.0 \
  --summary "Bingie look for Prism's windows - switches on automatically with the Bingie skin" \
  --icon zips/skin.bingie/resources/icon.png --fanart zips/skin.bingie/resources/fanart.jpg --out zips
python3 build_repo.py
```

(Same for Seren with `seren` in place of `prism`.) Refresh the Theme Manager zip in `themes/` too if you still want to offer it.

None of these add-ons have been tested in a real Kodi yet; they've only been checked against mocked Kodi modules.
