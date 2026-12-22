# BirdEye for Windows

Desktop `type` samples a delay between text elements. Defaults are 50–200 ms inclusive. Set `BIRDEYE_TYPE_MIN_MS` and `BIRDEYE_TYPE_MAX_MS` in the panel environment before launch to change the range. Use positive whole milliseconds with min below max. Actual key arrival times include Windows scheduling and input processing. Long text may exceed the caller's timeout. Check the field before retrying. Shortcuts and browser commands have separate timing.

Keep BirdEyeDesktop and Windows-Puppeteer-Command-Bridge side by side. Copy the same pair to a Windows machine and open Desktop.exe. No per-machine compilation is required. Desktop control uses Windows Forms and .NET Framework 4.x. Puppeteer uses the supplied Node dependencies and Node 22 or later.

The same-account interactive listener is idle in the tray. A translucent topmost, non-activating, click-through sidecard appears only during a desktop or browser operation; its separate Pause button remains clickable. Esc pauses only during an operation; use the tray Pause / Resume or Stop BirdEye at any time. A manual pause survives lock/unlock. The card closes when the operation completes, fails, or loses its owner; browser calls are checked for pause and heartbeat during execution. The cursor pulse retains its brief fade. Existing browsers are disconnected, never closed. The one-shot command bridge owns its subprocess tree and closes it on exit or cancellation; intentionally persistent services should use their existing managed service launcher. The idle listener remains available until explicitly stopped.

Run BirdEye.ps1 through the workspace in the same Windows account. Run describe for desktop capabilities and web describe for the original browser CLI. Use web tabs to connect to the existing browser. When the default debugging endpoint is unavailable the fallback reports Windows UI Automation window IDs and tab counts. For a configured debugging endpoint set BROWSER_CDP_URL or pass --endpoint. Set BIRDEYE_BROWSER_ROOT if the original browser folder is elsewhere. No browser launches automatically.

    .\BirdEye.ps1 web tabs
    .\BirdEye.ps1 cursor
    .\BirdEye.ps1 move 500 300
    .\BirdEye.ps1 motion 500 300 800
    .\BirdEye.ps1 frame 0 960 diff

Coordinates are physical desktop pixels. The move and click routes use smooth motion. Verify the foreground window ID with focus before input.

## Frame choices

Use frame DISPLAY WIDTH MODE. sha returns the PNG SHA-256. diff returns the hash, change flag and bounding box in resized pixels without image bytes. crop includes only the changed rectangle. full includes the entire image. last and lastcrop retrieve the stored image or region without recapturing. The agent chooses the mode. The first frame or a width change counts as fully changed. One frame per display is retained in memory until pause. The older capture command still returns a full PNG.

Use check while paused for the Windows control test. The optional motion-test.ps1 requires active permission and an idle pointer. It checks the current browser windows, moves the pointer and returns it if undisturbed. The original build and test scripts are development utilities.

Desktop motion uses distance, eight steps with CSS ease-out timing, and a fresh timing variation for each trip. The motion argument is a nominal speed reference in milliseconds (620 is normal). Set BIRDEYE_MOVE_MIN_MS and BIRDEYE_MOVE_MAX_MS before opening the strip to bound requested durations (defaults 220 and 1250, valid 16 to 3000, min below max). Actual elapsed time includes scheduling. Run test-travel.ps1 on an idle desktop to inspect duration and endpoint checks.

The marker follows the Letterblack Browser_Agent runtime archived on 2026-11-28. Desktop movement shows a click-through red marker at the pointer. Clicks pulse for 420 ms. The marker fades after 1.6 seconds of inactivity. Windows retains its system pointer. Run test-marker.ps1 with the panel active and the mouse idle to check the click, visible pixels, ring and fade. Browser click, fill and press use the archived page overlay on the existing CDP connection.
