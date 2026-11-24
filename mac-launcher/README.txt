Star Party — Mac Multi-User Launcher (Apple Silicon & Intel)
============================================================
1. Double-click "Start Star Party.command" (or run ./Start\ Star\ Party.command in Terminal).
   - If macOS warns about an internet download on first click: right-click -> Open -> Open
     (or run: xattr -dr com.apple.quarantine .).
   - Needs Node.js 18+ (brew install node).
2. Your browser opens the Multi-User Hub at http://127.0.0.1:8780/launcher.html.
3. Click "Open User 1", "Open User 2", "Open User 3", etc. to test multiple users at once
   (each ?profile= tab has its own sign-in; tabs never share a login).
4. Inside any tab, tap ASIAIR -> Find: the app talks to your ASIAIR through this launcher's local SMB bridge
   (Mac on the ASIAIR's Wi-Fi / hotspot, or the same home LAN). Only private LAN addresses
   (10.x, 172.16-31.x, 192.168.x) on the SMB port are ever bridged.

Star Party server
-----------------
The app starts on the live Star Party server automatically (the same server pointer the iPhone app reads).
To pin a server instead (first match wins):
  - STARPARTY_SERVER_URL=https://your-server ./Start\ Star\ Party.command
  - ./Start\ Star\ Party.command --server https://your-server   (remembered in server-url.txt)
  - put the URL on the first line of server-url.txt next to this file
Each tab can still change its server in the app; that choice is remembered per profile.

Options: --port 8790 (default 8780, next free port if busy), --no-open.
