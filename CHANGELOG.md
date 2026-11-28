Every version can be downloaded from [Releases](../../releases).

## v1.6

**Redesigned interface**
- Dark, Discord-style theme with Discord colors and blurple buttons; the start button turns into a red Stop button while idling
- Status, Discord, dummy game runner and game list info grouped in a card at the top
- New app icon (window, taskbar and EXE) and a dark title bar on Windows 10/11
- Rounded checkboxes and bold section headings on the Help tab
- When the window is short or display scaling is high, only the game list shrinks, so the buttons stay visible

## v1.5

**New game notifications**
- The game list updates itself every day, even while the app keeps idling
- When Discord adds games, a pop-up lists them, and new games get a ★ in the list for 14 days
- New "New games" option in the Show menu
- The first run of this version records the current games; you're notified about games added after that

**Auto-stop improvements**
- Turning auto-stop on or changing it mid-session now starts the countdown from that moment (in v1.4 it could stop right away if you had already idled longer than the limit)
- Half-typed values aren't applied, and invalid numbers revert to the last valid one

## v1.4

**Auto-stop**
- New "Stop automatically after N hours of idling" option on the Game hours tab: decimals are allowed and only time with Discord open counts; when the time is up, all dummy games stop and Windows can sleep again
- Also applies when games-played mode switches to hours mode at the end

## v1.3

**EXE build and Check & repair**
- First EXE build: no Python needed
- New Check & repair button: checks and fixes the data folder, the dummy game runner (rebuilt if missing, plus a test launch that catches antivirus blocks), the game list and Discord
- New Open Discord button; starting while Discord is closed offers to open it
- Crashes show an error pop-up and save the details to crash_log.txt
- start.bat can install Python for you and saves startup errors to last_error.txt
- Points you to the .NET Framework download if the C# compiler is missing

## v1.2

**Run at once and game filter**
- "Run at once" now goes up to 100 games (was 10)
- New Show menu in the game list: all games, opened before, or never opened; random picks follow it
