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
| `skin.bingie` | 3.0.0 | Bingie ported to Skin Shortcuts v3, with the hub icon set, notification restyle, the extra fonts Prism and Seren dialogs need on 4K, and the "Use Simkl" option. Built from the `Piers` branch of [Howarddj/skin.bingie](https://github.com/Howarddj/skin.bingie). |
| `plugin.video.tmdb.bingie.helper` | 1.0.5 | TMDb Bingie Helper with Simkl as an alternative to Trakt (login, scrobbling, watched status, resume points, sync menu), QR codes on the Simkl and Trakt logins, and a faster hand-off to Prism / Seren when you pick a title. |
| `plugin.video.prism.simkllists` | 1.4.0 | Companion for Prism: browse your Simkl custom lists, use them as widgets, and one "Simkl lists..." right-click entry to add or remove titles and create lists. Widget items carry Prism's clearlogos, ratings and watched indicators (read-only from Prism's data, with TMDB logos as a fallback). Prism itself isn't changed. Needs Simkl PRO/VIP. |
| `service.prism.screensaver` | 1.0.0 | Prism Screensaver Fix: Kodi swaps your screensaver for Dim while Prism's source list is open. This service closes the list and starts your real screensaver, or blanks the screen, without changing Prism. |

### Themes for Prism and Seren

These aren't Kodi add-ons, so Kodi's repository browser won't list them. Install them inside each add-on: **Tools > Theme Manager > Install Theme > Browse**, then pick the zip. Once installed they update themselves from their own repos.

- [`themes/prism.theme.bingie-1.3.1.zip`](themes/prism.theme.bingie-1.3.1.zip) ([source](https://github.com/Howarddj/prism.theme.bingie))
- [`themes/seren.theme.bingie-1.3.1.zip`](themes/seren.theme.bingie-1.3.1.zip) ([source](https://github.com/Howarddj/seren.theme.bingie))

## Dependencies from other repositories

`skin.bingie` also needs add-ons this repository doesn't carry:

- `script.bingie.helper`, `script.bingie.toolbox`, `script.bingie.widgets` (from the original Bingie author's repository)
- `script.skinshortcuts` 3.0.1 or later
- `resource.images.studios.coloured`, `resource.images.studios.white`, `plugin.program.autocompletion` (official Kodi repository)

Prism Simkl Lists and Prism Screensaver Fix need Prism (`plugin.video.prism`) from its own repository.

## Layout

- `repository.bingieplus/`: the repository add-on
- `src/`: source for the add-ons that live only here (helper 1.0.5, Simkl Lists, Screensaver Fix)
- `zips/`: what Kodi reads (`addons.xml`, `addons.xml.md5`, one folder of zips per add-on)
- `themes/`: Prism and Seren Theme Manager zips
- `build_repo.py`: rebuilds `zips/`

## Updating

1. Change the add-on and bump the `version` in its `addon.xml`.
2. Run `python3 build_repo.py /path/to/skin.bingie` (leave the path off if the skin hasn't changed).
3. Commit and push. Kodi picks up the new version on its next repository check.

None of these add-ons have been tested in a real Kodi yet; they've only been checked against mocked Kodi modules.
