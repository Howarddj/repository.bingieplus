# plugin.video.tmdb.bingie.helper

TMDb Helper for Bingie skin.

## Simkl support

Simkl can be used instead of Trakt for watched indicators, episode counts, resume points, scrobbling and the item sync context menu.

1. In **Settings > Accounts**, set **Sync provider** to **Simkl**.
2. Choose **Authenticate Simkl account...**, enter the code shown at https://simkl.com/pin and press **Allow**.

Sign-in uses Simkl AUTH V2 (OAuth 2.0 device flow). Access tokens last 7 days and are refreshed automatically.

A Simkl client ID is built in. To use your own Simkl app instead, enter its client ID in **Simkl client ID** (advanced settings level).

Script commands: `authenticate_simkl`, `revoke_simkl`, `sync_simkl`, `refresh_simkl_sync`. When Simkl is selected, `sync_trakt` opens the Simkl menu so existing skin buttons keep working. Trakt lists, calendars and stats still come from Trakt.
