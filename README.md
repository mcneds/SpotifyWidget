# SpotifyWidget

A small always-on-top Spotify desktop widget for Windows, built with Python and PyQt6.

SpotifyWidget shows the currently playing track and album art and provides previous, play/pause, and next controls in a compact frameless window. The widget can be dragged from the top handle and snaps to a desktop-icon-style grid when released.

## Features

- Current track title and artist
- Album artwork
- Previous, play/pause, and next controls
- Frameless, translucent, always-on-top window
- Draggable top handle
- Snaps to a desktop-style grid after dragging
- Spotify OAuth login with a local callback
- Refreshes playback state automatically
- Remembers Spotify authentication in a local `.spotify_cache` file
- First-run setup and credential management with Windows Credential Manager
- A local shortcut generated for the installation folder
- Automatic Windows/system proxy detection through Px
- Optional per-machine proxy overrides without editing tracked source files

## Requirements

- Windows
- Python 3.10 or newer
- A Spotify account with access to the Spotify Web API
- A Spotify Developer application

## Quick setup

### 1. Download SpotifyWidget

Clone the repository:

```powershell
git clone https://github.com/mcneds/SpotifyWidget.git
cd SpotifyWidget
```

or download and extract the repository ZIP from GitHub.

### 2. Create a Spotify application

1. Open the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
2. Create an application.
3. Copy its **Client ID** and **Client Secret**.
4. Add this redirect URI to the application's allowed redirect URIs:

```text
http://127.0.0.1:25566/callback
```

### 3. Run `setup.bat`

Double-click `setup.bat` in a writable folder. It creates or updates the `MediaWidget` Python environment, installs dependencies, creates `MediaWidget.lnk` in that folder and opens the widget. If shortcut creation fails, use `MediaWidget.bat` directly.

### 4. Connect Spotify

Enter the Client ID and Client Secret in **Connect Spotify Widget**, then choose **Save and connect**. Approve Spotify access in your browser. Closing setup before saving cancels launch.

Use `MediaWidget.lnk` or `MediaWidget.bat` next time. The launcher starts Px if necessary. Each Windows user and installation path has its own app credentials. Rerun setup after moving or reinstalling the widget.

## Change or reset credentials

Close the widget with **Esc** or **Ctrl+Q**. Open `Manage Spotify.bat`.

- **Save and connect** replaces the app details, clears the local Spotify session and starts browser authorization. The saved secret is never prefilled.
- **Reset** asks for confirmation before deleting this installation's Windows credential and `.spotify_cache`. Close the dialog to stay signed out, or enter new details.
- App credentials live in Windows Credential Manager. Spotify's OAuth tokens remain in the ignored `.spotify_cache` file. Keep the installation folder private. Reset does not revoke access at Spotify or remove legacy files.

### Upgrading from `credentials.py`

If you edited the tracked `credentials.py`, keep a private backup outside the repo before updating. Git may ask you to restore the old template before it can apply the deletion. Do not commit or stash secrets.

To import, place your old file beside `main.py` after updating. Click **Fill from credentials.py**, then **Save and connect**. Import reads literal string assignments only and never executes the file. If you used a custom callback, register the URI shown in setup and enter the details manually. Remove plaintext copies once you have verified sign-in. Reset never imports them automatically.

## Automatic proxy behavior

`main.py` talks to the local Px endpoint at:

```text
http://localhost:3128
```

The launcher starts Px automatically if it is not already running.

The default proxy mode is:

```text
auto
```

In auto mode, Px uses proxy definitions from Windows Internet Options or proxy environment variables when present. If no upstream proxy is configured, Px connects directly. This means the same `MediaWidget.bat` launcher can normally be used on a home network and on a corporate network without changing `main.py`.

### Per-machine configuration

If automatic detection is not enough, copy the example configuration:

```powershell
Copy-Item .\mediawidget_config.example.ps1 .\mediawidget_config.ps1
```

`mediawidget_config.ps1` is gitignored, so machine-specific proxy information will not be committed.

Available modes:

```powershell
$PxMode = "auto"
```

Automatically discover the Windows/system proxy, or connect directly if none exists.

```powershell
$PxMode = "direct"
```

Force all traffic through Px to connect directly without an upstream proxy.

```powershell
$PxMode = "proxy"
$PxProxy = "proxy.example.com:8080"
```

Force a particular upstream proxy.

### Environment-variable overrides

Environment variables take priority over `mediawidget_config.ps1`:

```powershell
$env:MEDIAWIDGET_PROXY_MODE = "proxy"
$env:MEDIAWIDGET_UPSTREAM_PROXY = "proxy.example.com:8080"
.\MediaWidget.bat
```

Valid values for `MEDIAWIDGET_PROXY_MODE` are:

```text
auto
direct
proxy
```

This is useful for temporary overrides without editing any files.

## Controls

| Action | Control |
|---|---|
| Move widget | Drag the handle at the top |
| Collapse or expand | The top-left arrow folds the player into a narrow drag bar. Click again to restore it |
| Toggle Liked Songs | Click the circled plus to save the song or the green check to remove it |
| Add to a playlist | Right-click or hold the plus or green check, then click + beside a playlist |
| Previous track | Left transport button |
| Play / pause | The center button switches immediately. Each press sends one command in click order. |
| Next track | Right transport button |
| Close | `X` in the upper-right |
| Close from keyboard | `Esc` or `Ctrl+Q` |

Long titles and artist names scroll continuously, pausing at the start and end. The widget checks playback every five seconds without restarting the scroll.

The first **+** opens Spotify in your browser to request library read and write access. Approving saves the song shown when you clicked. Playback works without library access. If you close the browser before approving, restart the widget to retry. Local files and episodes are excluded.

## Playlist picker

Right-click or hold the title's **+** or green check for half a second. Approve playlist access in the browser the first time. The picker keeps the song shown at the top even if playback advances. Use the search box to filter your playlists and collaborative playlists.

- Click a pin on the left to pin or unpin. Drag names to move rows within the pinned or unpinned group. Clear search to reorder.
- Click **+** on the right to add the song. The widget checks the selected playlist for duplicates first. The first check of a large playlist indexes its track URIs locally. Later checks compare the live Spotify snapshot ID and item count with the saved index. Adding a song through the widget updates the index immediately. External changes trigger a rebuild with progress shown in the picker. A check indicates the song was found or added. Liked Songs stays unchanged.
- Press **Esc** to close. Keyboard users can press Enter in search to focus a result, then use the arrow keys, **P** to pin and Enter to add.

The initial list follows Spotify's order. Pins and ordering are local and persist in the Git-ignored `.spotify_playlists.json` file. The picker opens from disk and refreshes on open after 15 minutes or when you click **Refresh**. It retains the order of existing IDs, updates names, removes missing playlists and appends new ones in Spotify order. Resetting the widget through **Manage Spotify.bat** clears this cache and the separate, Git-ignored track index in `.spotify_track_index.json`.

## Project files

```text
main.py                         Main PyQt6 widget and Spotify integration
spotify_setup.py                First-run and settings dialog
spotify_credentials.py          Credential Manager and legacy import
spotify_auth.py                 Refresh-token recovery
Manage Spotify.bat              Change or reset app credentials
create_shortcut.ps1             Generate the local Windows shortcut
setup.bat                       One-time Windows environment/dependency setup
run_mediawidget.ps1             Windows launcher and automatic Px setup
MediaWidget.bat                 Normal hidden launcher
mediawidget_config.example.ps1  Optional local proxy configuration template
requirements.txt                Python dependencies
MediaWidget.ico                 Application icon
play.svg                        Play icon
skip-backward.svg               Previous-track icon
skip-forward.svg                Next-track icon
```

Locally generated files such as `MediaWidget.lnk`, the `MediaWidget/` virtual environment, `.spotify_cache`, `__pycache__`, and `mediawidget_config.ps1` are ignored by Git.

## Troubleshooting

### `setup.bat` says Python was not found

Install Python 3 and make sure either the Windows Python launcher (`py`) or `python.exe` is available, then run `setup.bat` again.

### `Spotify auth error`

If a cached Spotify refresh token expires or is revoked, the widget automatically opens a new browser authorization. Finish signing in and the widget will resume without deleting `.spotify_cache` or restarting. If you close the authorization window before completing it, restart the widget to retry.

For other authentication errors, check that:

- The app details are correct. Use `Manage Spotify.bat` to replace them.
- `http://127.0.0.1:25566/callback` is registered as a redirect URI for your Spotify application.

### Setup cannot save credentials

Check that your Windows account can use Credential Manager and write to the installation folder. The error identifies the failed step and, where available, the Windows error code. If a saved entry is unreadable, use **Reset** in `Manage Spotify.bat` and enter the details again.

### Widget says `Nothing playing`

Start playback on Spotify first. The widget reads the currently active Spotify playback session/device.

### Px starts but cannot reach Spotify

Try forcing direct mode temporarily:

```powershell
$env:MEDIAWIDGET_PROXY_MODE = "direct"
.\MediaWidget.bat
```

If your network requires a specific proxy, create `mediawidget_config.ps1` and use:

```powershell
$PxMode = "proxy"
$PxProxy = "proxy.example.com:8080"
```

### `pythonw.exe not found` or `px.exe not found`

Run:

```text
setup.bat
```

It creates the expected virtual environment and installs the project dependencies.

## Tests

After setup, run this command from the install folder in PowerShell. The default suite uses mocked credentials and requires no Spotify account.

```powershell
.\MediaWidget\Scripts\python.exe -m unittest discover -s tests -v
```

Set `$env:SPOTIFY_WIDGET_TEST_VAULT = "1"` to include the Windows integration test. It saves, verifies and removes dummy values under a unique temporary path.

## Notes

This project is an independent Spotify Web API client and is not affiliated with or endorsed by Spotify.
