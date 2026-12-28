# FM27 Assistant

An always-on-top assistant for Football Manager 27 on Windows. A fan project, not connected with Sports Interactive or SEGA. Everything it learns stays on your PC.

**Easiest:** run `FM27AssistantSetup.exe`. It brings everything it needs, so you don't have to install Python. When a newer version is out, a message at the top of the assistant says so: click **Install and restart**.

**From the source files:** needs Python 3.11 for the overlay and Python 3.13 for reading saves (see “Save import” below).

Run `start.bat`. FM27 must be windowed or borderless for the overlay to sit on top.

- **Ctrl+Shift+S** scans the current FM27 screen. **Ctrl+Shift+H** minimises the overlay or brings it back. It has its own button on the Windows taskbar, and opening the assistant twice just brings back the one you have.
- **Your save is imported automatically** whenever you save in FM27: squad, matches, tactic, fixtures and training. Scans are optional extras, mainly for tactic instructions and stars.
- Squad list scans need the Player, Position and Ability columns. Picked, Potential, CON, Shp, Fatigue, Mor and Expires improve the advice.
- Only visible rows are read, so scroll and widen the list to show everyone.
- Match results: scan the post-match page after scanning your Squad list. Scroll the player list and scan again to add substitutes.
- Tactics: scan both Team Shape and Team Instructions. In-possession settings are used; out-of-possession ones are only saved as text.
- Training screens are saved with their text, but don't affect advice yet.

Data is in `%USERPROFILE%\.fm-assistant\data`: `fm.db` (SQLite) and the original images in `scans`.

Each imported in-game day also keeps a snapshot of the whole game world in `data\snapshots`, about 4 MB each, for training models later. Snapshots include values FM hides (exact ability, potential, personality). The advice never uses those.

**Rating model:** `train.py` learns which visible attributes lead to good match ratings, from the latest snapshot of each career. It is used only if it beats the hand-set weights in `picker.py` on players it hasn't seen. The overlay retrains it after every 14 in-game days. Results are in `data\models\rating.json`. Goalkeepers always use the hand-set weights.

**Pages:** Today (what to do now: Done hides advice for 28 in-game days, Ignore hides it for good, match advice only applies to that match), Next match (click a position to see why), Report, Training, Planner, Squad. Click any player's name for his card. Everything refreshes by itself when you save in FM27.

**Second screen:** the screen icon moves the window to your other screen and opens it out, with Today, the pages and the player card side by side. Any window at least 1,050 wide does the same. Size and place are remembered.

**Between saves:** every 8 seconds (3 while a match has no report) the overlay looks at the date in FM27's top bar, and reads it only when it has changed. Once a match has passed it moves on to the next opponent and asks you to save. While a match has no report, it also watches for FM27's match page: leave it open for about 15 seconds and the report is read from the screen. Everything else (squads, signings, injuries) only comes from a save. Turn this off in Settings.

**Colours:** green is good, amber is something to watch, red is a problem, blue is a link or something of yours. Anything ordinary stays grey or white.

**App updates:** Settings has “Check for an update”, which looks at the releases of the GitHub repository named in `update.py` (`REPO`). A release must be tagged like `v1.2.0`, with `VERSION` in `update.py` matching. It is checked before it replaces anything, and the old files are kept in `%USERPROFILE%\.fm-assistant\previous`.

**Planner pitch:** the rank is your first choice's quality against the league. Cover counts players who know the position and aren't first choice elsewhere; it is weak when the best of them is more than a point below your first choice.

**Squad page:** “Plays” is the position with the highest familiarity. “Retrain to” is the position in your formation, not yet learned, where his attributes compare best with the league's players; green means he'd stand out more there than where he plays now (`picker.retrain`). Click a player for details.

**Signings:** players you can afford on both fee and wages always come first, and the shortlist adds up what everyone on it would cost. every save import checks the player database for free agents, affordable transfers and loans that would improve your weakest positions compared with your league rivals. `save_export.py` (`market`) decides who is realistic and `market.py` ranks them. Attributes are exact even for unscouted players; potential is never used.

**Shortlist:** under each suggestion in Planner, Compare shows him beside your current starter, Copy name puts his name on the clipboard for FM27's search, Shortlist keeps track of him, and Rule out brings up the next best option. Marks are kept per career.

**Update suggestions:** the button at the top of the Planner imports a newer save if there is one. If not, it works the suggestions out again.

**Turned down:** “Rejected contract” and “Club won't sell” set a player aside for about 30 in-game days (`WAIT` in `today.py`), then he is suggested again and Today reminds you. The date is a guess you can move by a week at a time: the save doesn't hold the real one. Suggestions also show when you have a live bid in.

**Training changes** name a date and a session (1 to 3, top to bottom on FM27's Training screen). They avoid match days and the days either side, use a rest slot first, and otherwise only replace sessions the save doesn't name.

**Progress:** Training compares visible attributes with your oldest save between 3 weeks and 4 months back. Young players are called out for not improving only after 8 weeks.

**Squad columns:** drag the edge of a heading to resize it. “Lock columns” stops them moving, and “Reset widths” puts them back. Both are remembered.

**Rotation:** the Next match page plans the next three matches: who to rest, who should start instead, and who needs minutes (`rotation.py`). Fitness is a forecast from days between matches, stamina and past recovery, and is redone after every save. If the clock has passed a match you haven't saved, the picked team is assumed to have played it.

**Rest:** FM27's “Rst” tag isn't in the save. Open FM27's squad list and press Scan to bring the tags in, or click “Mark as needing rest” under the player on the Next match page or on their card. They then start only if nobody else is close, for 10 in-game days or until you click “Rested now”. Anyone with a rest tag, or stamina of 8 or less, gets a planned change after an hour, before the match and in the live suggestions (`rest.py`).

**Substitutes:** the Next match page suggests a bench and which changes to make after an hour, when you need a goal and when you are ahead (`subs.py`).

**Opposition instructions:** who to press, mark, tackle hard or show onto the weaker foot, comparing the opponent's regulars with the league's (`opposition.py`).  
**Set pieces:** takers, who to aim for and who stays back, for the team on show (`setpieces.py`).  
**Doesn't suit your tactic:** warns when a picked player is far below the league in what your style, or an instruction you've scanned, relies on in his position, such as a slow striker in a counter-attack. It names someone who suits it better if there is one (`tactic.clashes`).  
**Formation builder:** press Formations on the Next match page, then drag positions or pick a ready-made shape to see how well your players suit it (`formation.py`). Switch between In possession and Out of possession to see and change where the same players stand with and without the ball; it starts from the shapes in your save. “Use this formation” makes every page work from it. FM27 itself is never changed.

**Tactic check:** press Tactic check on the Next match page to see which styles of play and team instructions suit your players, compared with the best at every other club in your league (`tactic.py`). It reads your style and mentality from the save. Scan the tactics screen to compare your instructions too. FM27 itself is never changed.

**During a match:** the assistant reads the clock, the score and the Squad strip on FM27's match screen every few seconds, and suggests changes: who is tiring or playing badly and who to bring on, when to chase a goal or protect a lead, and what the match stats say (`live.py`). Keep the Squad strip along the bottom of FM27 open. It only looks at pictures of the game's window, never changes anything, and can be switched off in Settings.

**Season trends:** press Season trends on the Report page for league position, results, performance and player form over the season (`trends.py`). A change is only called up or down after six matches, and when it is bigger than your matches usually vary by.

**Youth watch:** press Youth watch on the Squad page for every player of 21 and under at the club or out on loan: how they compare with others the same age at your league rivals, how they are developing, and whether to play, loan, keep or release them (`youth.py`). Hidden potential is never used.

**Contracts:** who to renew, sell or let go, from rating against the league, age, wage, value and dates (`contracts.py`). “Rejected” hides a player for about four weeks, “Not keeping” moves him to his own list. Offers are based on what similar players at league rivals earn. Hidden potential is never used.

**Badges:** match ratings are solid green from 8.0, tinted green from 7.3, amber at 6.4 or less and red at 6.0 or less. Player ratings use the same scale against your league's average for the position (+1, +0.3, -0.3, -1).

**Swap checker:** on Next match, choose one of the next three matches, click a position, then “Try” beside another player. Each change shows what it does to the team and why, using the fitness expected on the day (`swap.py`). Teams you change for one match count towards tiredness in the next. Nothing in FM27 changes.

**Compare players:** open a player's card and press Compare, then click anyone else on any page: your squad, youth players or suggested signings. It shows who is better in the position you choose and which attributes make the difference (`versus.py`).

**Compact strip:** the shrink button beside Minimise turns the window into a slim bar with your next match and the three most urgent things to do, for playing on one screen (`slim.py`). Click one to open its page, tick it when done, drag the bar anywhere, and double-click it for the full window.

**Settings (gear icon):** dark, midnight, light or lavender skin (previewed as you choose), text size, opacity, your own transfer and wage limits, ages to sign and loans. Saved in `data\settings.json`.

**After an FM27 update:** if the save can't be read, or only partly, the overlay says so. Settings has “Check for an update”, which installs the newest fmsave from PyPI, tests it on your save, and goes back to the old version if it reads less.

**Scorecard:** every save import records the rating expected for each outfield player. After the match, the Scorecard tab compares that with the real ratings. Save before each match, and again afterwards. The rules are at the top of `scorecard.py`: only competitive matches predicted in advance count, and there is no verdict before 10 of them.

Save import uses fmsave in its own Python 3.13, `%USERPROFILE%\.fm-assistant\savenv`. To recreate it: make a Python 3.13 virtual environment there and `pip install -r requirements-save.txt`. FM27 patches can break it until fmsave is updated (see above).

Tests: `%USERPROFILE%\.fm-assistant\venv\Scripts\python -m pytest`. They use real screenshots and a real save, so they are kept out of the public repository.

If the overlay does not appear, errors are in `%USERPROFILE%\.fm-assistant\overlay.log`.
